from fastapi import FastAPI, UploadFile, File, HTTPException, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import time
import fitz
import re
import json
from typing import Literal
from backend.config import settings, ROOT
from backend.database import init_db, connect, rows, row
from backend.auth import auth_is_enabled, get_current_user_id, get_file_user_id
from backend.services.ai import ask, extract_image_text, local_tutor, smalltalk_response

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}

app = FastAPI(title="Smart Study", version="1.0.0", description="AI-powered study assistant API")
app.mount("/assets", StaticFiles(directory=ROOT / "frontend" / "assets"), name="assets")


def document_file_type(filename: str) -> Literal["image", "pdf"]:
    return "image" if Path(filename or "").suffix.lower() in IMAGE_EXTENSIONS else "pdf"


def document_media_type(filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if ext == ".png":
        return "image/png"
    return "application/pdf"


def _public_doc_summary(item: dict) -> dict:
    return {
        "id": item["id"],
        "title": item["title"],
        "pages": item["pages"],
        "created_at": item["created_at"],
        "file_type": document_file_type(item.get("stored_name") or item.get("filename") or ""),
    }


def _resolve_upload_path(stored_name: str) -> Path | None:
    if not stored_name:
        return None
    uploads_dir = (settings.data_dir / "uploads").resolve()
    target = (uploads_dir / stored_name).resolve()
    if target.parent != uploads_dir or not target.is_file():
        return None
    return target


def _load_document_image(stored_name: str) -> tuple[bytes, str] | tuple[None, None]:
    if document_file_type(stored_name) != "image":
        return None, None
    if settings.database_url:
        stored = row("SELECT content FROM document_files WHERE stored_name=?", (stored_name,))
        return (bytes(stored["content"]), document_media_type(stored_name)) if stored else (None, None)
    path = _resolve_upload_path(stored_name)
    if not path:
        return None, None
    return path.read_bytes(), document_media_type(stored_name)


def _validate_and_normalize_image(content: bytes) -> tuple[bytes, str, str]:
    try:
        from PIL import Image, ImageOps
        with Image.open(BytesIO(content)) as probe:
            probe.verify()
        with Image.open(BytesIO(content)) as img:
            fmt = (img.format or "").upper()
            if fmt not in {"JPEG", "PNG"}:
                raise HTTPException(400, "Please upload a valid JPG or PNG image.")
            canonical_ext = ".jpg" if fmt == "JPEG" else ".png"
            media_type = "image/jpeg" if fmt == "JPEG" else "image/png"
            exif = img.getexif()
            orientation = exif.get(274, 1) if exif else 1
            if orientation != 1:
                transposed = ImageOps.exif_transpose(img)
                if fmt == "JPEG" and transposed.mode not in ("RGB", "L"):
                    transposed = transposed.convert("RGB")
                out = BytesIO()
                save_kwargs = {"format": fmt, "quality": 92} if fmt == "JPEG" else {"format": fmt}
                transposed.save(out, **save_kwargs)
                normalized = out.getvalue()
                if len(normalized) <= settings.max_upload_mb * 1024 * 1024:
                    return normalized, canonical_ext, media_type
            return content, canonical_ext, media_type
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "This image could not be read. Please upload a valid JPG or PNG file.")


@app.on_event("startup")
def startup():
    init_db()


@app.get("/")
def home():
    return FileResponse(ROOT / "frontend" / "index.html")


@app.get("/privacy.html")
def privacy():
    return FileResponse(ROOT / "frontend" / "privacy.html")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(ROOT / "frontend" / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/service-worker.js")
def service_worker():
    return FileResponse(
        ROOT / "frontend" / "service-worker.js",
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
    )


@app.get("/api/health")
def health():
    provider = "Gemini" if settings.gemini_api_key else "OpenRouter" if settings.openrouter_api_key else "Groq" if settings.groq_api_key else None
    return {"status": "healthy", "application": "Smart Study", "ai_configured": bool(provider), "ai_provider": provider}


@app.get("/api/config")
def public_config():
    return {
        "supabase_url": settings.supabase_url,
        "supabase_publishable_key": settings.supabase_publishable_key,
        "auth_required": auth_is_enabled(),
    }


@app.get("/api/dashboard")
def dashboard(user_id: str = Depends(get_current_user_id)):
    recent = rows(
        "SELECT id,title,filename,stored_name,pages,created_at FROM documents WHERE user_id=? ORDER BY id DESC LIMIT 5",
        (user_id,),
    )
    return {
        "documents": row("SELECT count(*) n FROM documents WHERE user_id=?", (user_id,))["n"],
        "quizzes": row("SELECT count(*) n FROM quiz_sessions WHERE user_id=?", (user_id,))["n"],
        "flashcards": row("SELECT count(*) n FROM flashcards WHERE user_id=?", (user_id,))["n"],
        "tasks": row("SELECT count(*) n FROM study_tasks WHERE user_id=? AND completed=0", (user_id,))["n"],
        "recent_documents": [_public_doc_summary(item) for item in recent],
        "tasks_list": rows(
            "SELECT * FROM study_tasks WHERE user_id=? AND completed=0 ORDER BY due_date IS NULL,due_date LIMIT 5",
            (user_id,),
        ),
    }


@app.get("/api/documents")
def documents(q: str = "", user_id: str = Depends(get_current_user_id)):
    items = rows(
        "SELECT id,title,filename,stored_name,pages,created_at FROM documents WHERE user_id=? AND LOWER(title) LIKE LOWER(?) ORDER BY id DESC",
        (user_id, f"%{q}%"),
    )
    return [_public_doc_summary(item) for item in items]


@app.post("/api/documents")
async def upload_document(file: UploadFile = File(...), user_id: str = Depends(get_current_user_id)):
    ext = Path(file.filename).suffix.lower() if file.filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, "Please upload a PDF, JPG, or PNG file.")
    content = await file.read()
    if not content:
        raise HTTPException(400, "The uploaded file is empty.")
    if len(content) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(400, f"File exceeds {settings.max_upload_mb} MB limit.")

    if ext == ".pdf":
        stored = f"{uuid4().hex}.pdf"
        path = settings.data_dir / "uploads" / stored
        if not settings.database_url: path.write_bytes(content)
        try:
            pdf = fitz.open(stream=content, filetype="pdf")
            page_text = [(i + 1, p.get_text()) for i, p in enumerate(pdf)]
            pdf.close()
        except Exception:
            path.unlink(missing_ok=True)
            raise HTTPException(400, "This PDF could not be read.")
        file_type = "pdf"
    else:
        normalized_bytes, canonical_ext, media_type = _validate_and_normalize_image(content)
        stored = f"{uuid4().hex}{canonical_ext}"
        path = settings.data_dir / "uploads" / stored
        if not settings.database_url: path.write_bytes(normalized_bytes)
        extracted = ""
        if settings.groq_api_key or settings.openrouter_api_key or settings.gemini_api_key:
            text_out, ok = await run_in_threadpool(extract_image_text, normalized_bytes, media_type)
            if ok and text_out.strip():
                extracted = text_out.strip()
        page_text = [(1, extracted)]
        file_type = "image"

    title = Path(file.filename).stem
    with connect() as con:
        if settings.database_url:
            con.execute(
                "INSERT INTO document_files(stored_name,user_id,content) VALUES(?,?,?)",
                (stored, user_id, content if ext == ".pdf" else normalized_bytes),
            )
        cur = con.execute(
            "INSERT INTO documents(user_id,title,filename,stored_name,pages,text_content) VALUES(?,?,?,?,?,?)",
            (user_id, title, file.filename, stored, len(page_text), "\n".join(t for _, t in page_text)),
        )
        did = cur.lastrowid
        for pg, text in page_text:
            for chunk in [text[i:i + 1200] for i in range(0, len(text), 1200) if text[i:i + 1200].strip()]:
                con.execute(
                    "INSERT INTO document_chunks(user_id,document_id,page_number,content) VALUES(?,?,?,?)",
                    (user_id, did, pg, chunk),
                )
    return {"id": did, "title": title, "pages": len(page_text), "file_type": file_type, "has_text": any(t.strip() for _, t in page_text)}


class DocumentTextUpdate(BaseModel):
    text_content: str = Field(max_length=100000)


@app.patch("/api/documents/{document_id}/text")
def update_document_text(document_id: int, payload: DocumentTextUpdate, user_id: str = Depends(get_current_user_id)):
    item = row("SELECT id FROM documents WHERE id=? AND user_id=?", (document_id, user_id))
    if not item:
        raise HTTPException(404, "Document not found")
    cleaned = payload.text_content.strip()
    with connect() as con:
        con.execute("UPDATE documents SET text_content=? WHERE id=? AND user_id=?", (cleaned, document_id, user_id))
        con.execute("DELETE FROM document_chunks WHERE document_id=? AND user_id=?", (document_id, user_id))
        for chunk in [cleaned[i:i + 1200] for i in range(0, len(cleaned), 1200) if cleaned[i:i + 1200].strip()]:
            con.execute(
                "INSERT INTO document_chunks(user_id,document_id,page_number,content) VALUES(?,?,?,?)",
                (user_id, document_id, 1, chunk),
            )
    return {"ok": True, "has_text": bool(cleaned)}


@app.get("/api/documents/{document_id}")
def document(document_id: int, user_id: str = Depends(get_current_user_id)):
    item = row(
        "SELECT id,title,filename,stored_name,pages,text_content,created_at FROM documents WHERE id=? AND user_id=?",
        (document_id, user_id),
    )
    if not item:
        raise HTTPException(404, "Document not found")
    return {
        "id": item["id"],
        "title": item["title"],
        "pages": item["pages"],
        "text_content": item["text_content"],
        "created_at": item["created_at"],
        "file_type": document_file_type(item.get("stored_name") or item.get("filename") or ""),
    }


@app.get("/api/documents/{document_id}/file")
def document_file(document_id: int, user_id: str = Depends(get_file_user_id)):
    item = row("SELECT stored_name,filename FROM documents WHERE id=? AND user_id=?", (document_id, user_id))
    if not item:
        raise HTTPException(404, "Document not found")
    if settings.database_url:
        stored = row(
            "SELECT content FROM document_files WHERE stored_name=? AND user_id=?",
            (item["stored_name"], user_id),
        )
        if not stored: raise HTTPException(404, "Document file not found")
        from fastapi.responses import Response
        return Response(bytes(stored["content"]), media_type=document_media_type(item["filename"]))
    path = _resolve_upload_path(item["stored_name"])
    if not path:
        raise HTTPException(404, "Document file not found")
    return FileResponse(path, media_type=document_media_type(item["stored_name"] or item["filename"]))


@app.delete("/api/documents/{document_id}")
def delete_document(document_id: int, user_id: str = Depends(get_current_user_id)):
    item = row("SELECT stored_name FROM documents WHERE id=? AND user_id=?", (document_id, user_id))
    if not item:
        raise HTTPException(404, "Document not found")
    path = _resolve_upload_path(item["stored_name"])
    if path:
        path.unlink(missing_ok=True)
    with connect() as con:
        if settings.database_url:
            con.execute("DELETE FROM document_files WHERE stored_name=? AND user_id=?", (item["stored_name"], user_id))
        con.execute("DELETE FROM documents WHERE id=? AND user_id=?", (document_id, user_id))
    return {"ok": True}


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    document_id: int | None = None
    conversation_id: int | None = None


# Keep slow model calls outside the hosting proxy's request window.
_chat_workers = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tutor")
_chat_jobs = {}
_chat_jobs_lock = Lock()
_CHAT_JOB_TTL = 600


@app.post("/api/chat/jobs", status_code=202)
def start_chat_job(req: ChatRequest, user_id: str = Depends(get_current_user_id)):
    now = time.monotonic()
    with _chat_jobs_lock:
        for job_id, job in list(_chat_jobs.items()):
            if now - job[0] > _CHAT_JOB_TTL and job[2].done():
                del _chat_jobs[job_id]
        if len(_chat_jobs) >= 1000:
            raise HTTPException(503, "The tutor is busy. Please try again shortly.")
        job_id = str(uuid4())
        future = _chat_workers.submit(chat, req, user_id)
        _chat_jobs[job_id] = (now, user_id, future)
    return {"job_id": job_id}


@app.get("/api/chat/jobs/{job_id}")
def chat_job_status(job_id: str, user_id: str = Depends(get_current_user_id)):
    with _chat_jobs_lock:
        job = _chat_jobs.get(job_id)
    if not job or job[1] != user_id:
        raise HTTPException(404, "Tutor request expired or was interrupted. Please send it again.")
    future = job[2]
    if not future.done():
        return {"status": "pending"}
    try:
        return {"status": "complete", "result": future.result()}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "The tutor could not finish this request. Please try again.")


@app.post("/api/chat")
def chat(req: ChatRequest, user_id: str = Depends(get_current_user_id)):
    context = ""
    sources = []
    relevant = []
    image_bytes = None
    image_mime = None
    is_image = False
    doc = None

    if req.document_id:
        doc = row(
            "SELECT title,stored_name,filename,text_content FROM documents WHERE id=? AND user_id=?",
            (req.document_id, user_id),
        )
        if not doc:
            raise HTTPException(404, "Document not found")
        is_image = document_file_type(doc.get("stored_name") or doc.get("filename") or "") == "image"
        if is_image:
            image_bytes, image_mime = _load_document_image(doc.get("stored_name") or "")

        terms = set(re.findall(r"[a-zA-Z0-9]{3,}", req.question.lower()))
        candidates = rows(
            "SELECT content,page_number FROM document_chunks WHERE document_id=? AND user_id=?",
            (req.document_id, user_id),
        )
        ranked = sorted(
            ((sum(1 for term in terms if term in chunk["content"].lower()), chunk) for chunk in candidates),
            key=lambda item: item[0],
            reverse=True,
        )
        relevant = [chunk for score, chunk in ranked[:4] if score > 0]
        if is_image and not relevant and candidates:
            relevant = candidates[:4]

        if is_image and image_bytes:
            text_hint = "\n".join(x["content"] for x in relevant) if relevant else doc["text_content"][:8000].strip()
            context = (
                "Analyze the attached study image"
                + (" and its extracted text" if text_hint else "")
                + " to answer the student's question clearly. Ground your answer in what is visible in the image and say if something is unclear or missing."
                + (f"\n\nExtracted text/notes:\n{text_hint}" if text_hint else "")
            )
            sources = [{"document": doc["title"], "page": 1}]
        elif relevant:
            context = "Use only this document context and say if insufficient:\n" + "\n".join(x["content"] for x in relevant)
            sources = [{"document": doc["title"], "page": x["page_number"]} for x in relevant]
        else:
            context = "No relevant passages were found in the selected document. Tell the user the document search could not find an answer; do not answer from general knowledge."

    with connect() as con:
        cid = req.conversation_id
        if cid:
            owned = row("SELECT id FROM conversations WHERE id=? AND user_id=?", (cid, user_id))
            if not owned:
                raise HTTPException(404, "Conversation not found")
        if not cid:
            cid = con.execute(
                "INSERT INTO conversations(user_id,title) VALUES(?,?)",
                (user_id, req.question[:60]),
            ).lastrowid
        con.execute(
            "INSERT INTO chat_messages(user_id,conversation_id,role,content) VALUES(?,?,?,?)",
            (user_id, cid, "user", req.question),
        )
        greeting = smalltalk_response(req.question)
        if greeting:
            answer, live = greeting, False
        elif settings.gemini_api_key or settings.openrouter_api_key or settings.groq_api_key:
            if image_bytes and image_mime:
                answer, live = ask(req.question, context, image_bytes=image_bytes, image_mime=image_mime)
            else:
                answer, live = ask(req.question, context)
            if not live:
                if relevant:
                    answer += "\n\n" + local_tutor(req.question, relevant)
                elif not req.document_id:
                    answer += "\n\n" + local_tutor(req.question, relevant)
        else:
            if relevant or not req.document_id:
                answer, live = local_tutor(req.question, relevant), False
            elif is_image:
                answer, live = (
                    "This is an uploaded image without extracted text yet. Configure a vision-capable AI key (such as Gemini) to analyze JPG and PNG images.",
                    False,
                )
            else:
                answer, live = (
                    "I couldn’t find a passage that matches this question in the selected document. Try a key term from the document or ask about another section. I won’t make up a document-based answer.",
                    False,
                )
        con.execute(
            "INSERT INTO chat_messages(user_id,conversation_id,role,content,sources) VALUES(?,?,?,?,?)",
            (user_id, cid, "assistant", answer, str(sources)),
        )
    provider = "local" if greeting else "gemini" if settings.gemini_api_key else "openrouter" if settings.openrouter_api_key else "groq"
    needs_ocr = bool(is_image and not live and not (doc and (doc.get("text_content") or "").strip()))
    return {"conversation_id": cid, "answer": answer, "sources": sources, "live_ai": live, "mode": provider if live or greeting else "offline", "needs_ocr": needs_ocr}


class QuizRequest(BaseModel):
    topic: str = Field(default="", max_length=200)
    document_id: int | None = None
    count: int = Field(default=5, ge=3, le=10)
    difficulty: Literal["Easy", "Medium", "Hard"] = "Medium"


@app.post("/api/quizzes/generate")
def generate_quiz(req: QuizRequest, user_id: str = Depends(get_current_user_id)):
    title = req.topic.strip()
    context = ""
    image_bytes = None
    image_mime = None
    doc = None

    if req.document_id:
        doc = row(
            "SELECT title,stored_name,filename,text_content FROM documents WHERE id=? AND user_id=?",
            (req.document_id, user_id),
        )
        if not doc:
            raise HTTPException(404, "Document not found")
        title = doc["title"]
        is_image = document_file_type(doc.get("stored_name") or doc.get("filename") or "") == "image"
        if is_image:
            image_bytes, image_mime = _load_document_image(doc.get("stored_name") or "")
        extracted_text = (doc.get("text_content") or "")[:18000]
        if not extracted_text.strip() and not image_bytes:
            raise HTTPException(400, "This document has no readable text or image content to generate a quiz from.")
        if image_bytes:
            text_part = f"\n\nExtracted text/notes:\n{extracted_text}" if extracted_text.strip() else ""
            context = (
                "Create questions grounded only in the attached study image"
                + (" and source text" if text_part else "")
                + ". Do not invent unsupported facts."
                + text_part
            )
        else:
            context = "Create questions grounded only in this source. Do not invent unsupported facts.\n" + extracted_text
    elif not title:
        raise HTTPException(400, "Enter a topic or choose a document.")

    prompt = (
        f"Create exactly {req.count} {req.difficulty.lower()} multiple-choice study questions about {title}. "
        "Return only valid JSON with this schema: {\"questions\":[{\"question\":string,\"options\":[string,string,string,string],\"answer\":integer from 0 to 3,\"explanation\":string}]}. "
        "Each question must have one unambiguous correct answer and useful distractors."
    )
    if image_bytes and image_mime:
        generated, live = ask(prompt, context, image_bytes=image_bytes, image_mime=image_mime)
        if not live and doc and (doc.get("text_content") or "").strip():
            text_context = "Create questions grounded only in this source. Do not invent unsupported facts.\n" + doc["text_content"][:18000]
            generated, live = ask(prompt, text_context)
    else:
        generated, live = ask(prompt, context)
    if not live:
        raise HTTPException(503, generated)
    try:
        cleaned = generated.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.I)
        questions = json.loads(cleaned)["questions"]
        if len(questions) != req.count:
            raise ValueError("wrong question count")
        for question in questions:
            if (not isinstance(question.get("question"), str) or len(question.get("options", [])) != 4
                    or not isinstance(question.get("answer"), int) or question["answer"] not in range(4)):
                raise ValueError("invalid question structure")
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(502, "The AI returned an invalid quiz. Please try generating it again.")
    with connect() as con:
        session_id = con.execute(
            "INSERT INTO quiz_sessions(user_id,title,total) VALUES(?,?,?)",
            (user_id, title, len(questions)),
        ).lastrowid
        for position, question in enumerate(questions, 1):
            con.execute(
                "INSERT INTO quiz_questions(user_id,session_id,position,prompt,options_json,correct_index,explanation) VALUES(?,?,?,?,?,?,?)",
                (user_id, session_id, position, question["question"], json.dumps(question["options"]), question["answer"], question.get("explanation", "")),
            )
    return {
        "id": session_id,
        "title": title,
        "difficulty": req.difficulty,
        "questions": [{"position": i, "question": q["question"], "options": q["options"]} for i, q in enumerate(questions, 1)],
    }


class QuizSubmission(BaseModel):
    answers: list[int]


@app.post("/api/quizzes/{session_id}/submit")
def submit_quiz(session_id: int, submission: QuizSubmission, user_id: str = Depends(get_current_user_id)):
    questions = rows(
        "SELECT id,position,prompt,options_json,correct_index,explanation FROM quiz_questions WHERE session_id=? AND user_id=? ORDER BY position",
        (session_id, user_id),
    )
    if not questions:
        raise HTTPException(404, "Quiz not found")
    session = row("SELECT score FROM quiz_sessions WHERE id=? AND user_id=?", (session_id, user_id))
    if session["score"] is not None:
        raise HTTPException(409, "This quiz has already been submitted.")
    if len(submission.answers) != len(questions) or any(a not in range(4) for a in submission.answers):
        raise HTTPException(400, "Please answer every question before submitting.")
    review = []
    score = 0
    with connect() as con:
        for q, selected in zip(questions, submission.answers):
            correct = selected == q["correct_index"]
            score += int(correct)
            con.execute(
                "INSERT INTO quiz_answers(user_id,question_id,selected_index,is_correct) VALUES(?,?,?,?)",
                (user_id, q["id"], selected, int(correct)),
            )
            options = json.loads(q["options_json"])
            review.append({
                "question": q["prompt"],
                "options": options,
                "selected": selected,
                "correct": q["correct_index"],
                "is_correct": correct,
                "explanation": q["explanation"],
            })
        con.execute("UPDATE quiz_sessions SET score=? WHERE id=? AND user_id=?", (score, session_id, user_id))
    return {"score": score, "total": len(questions), "review": review}


@app.get("/api/quizzes")
def quiz_history(user_id: str = Depends(get_current_user_id)):
    return rows(
        "SELECT id,title,score,total,created_at FROM quiz_sessions WHERE user_id=? ORDER BY id DESC LIMIT 20",
        (user_id,),
    )


class Task(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    subject: str = ""
    due_date: str = ""
    priority: str = "Medium"


@app.get("/api/tasks")
def tasks(user_id: str = Depends(get_current_user_id)):
    return rows(
        "SELECT * FROM study_tasks WHERE user_id=? ORDER BY completed,due_date IS NULL,due_date",
        (user_id,),
    )


@app.post("/api/tasks")
def add_task(task: Task, user_id: str = Depends(get_current_user_id)):
    with connect() as con:
        ident = con.execute(
            "INSERT INTO study_tasks(user_id,title,subject,due_date,priority) VALUES(?,?,?,?,?)",
            (user_id, task.title, task.subject, task.due_date or None, task.priority),
        ).lastrowid
    return {"id": ident}


@app.patch("/api/tasks/{task_id}/toggle")
def toggle(task_id: int, user_id: str = Depends(get_current_user_id)):
    with connect() as con:
        cur = con.execute(
            "UPDATE study_tasks SET completed=1-completed WHERE id=? AND user_id=?",
            (task_id, user_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(404, "Task not found")
    return {"ok": True}


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int, user_id: str = Depends(get_current_user_id)):
    with connect() as con:
        cur = con.execute("DELETE FROM study_tasks WHERE id=? AND user_id=?", (task_id, user_id))
        if cur.rowcount == 0:
            raise HTTPException(404, "Task not found")
    return {"ok": True}
