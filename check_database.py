"""Check the configured database without displaying connection details."""
import psycopg
from backend.config import settings

if not settings.database_url or '[YOUR' in settings.database_url:
    print('Database URL missing or still contains a placeholder.')
else:
    try:
        with psycopg.connect(settings.database_url, connect_timeout=10) as connection:
            result = connection.execute('SELECT 1').fetchone()
            print('Database connection successful.' if result == (1,) else 'Unexpected query result.')
    except Exception as error:
        print('Database connection failed:', type(error).__name__)
        message = str(error).lower()
        if 'failed to resolve' in message or 'getaddrinfo' in message: print('Reason: DNS resolution failed.')
        elif 'ipv6' in message or 'address family' in message: print('Reason: IPv6 connection unavailable. Try the session pooler URI.')
        elif 'invalid' in message or 'parse' in message: print('Reason: invalid connection string format.')
        elif 'authentication' in message: print('Reason: authentication failed.')
        elif 'password authentication failed' in message: print('Reason: password authentication failed.')
        elif 'could not translate host name' in message: print('Reason: database hostname could not be resolved.')
        elif 'network is unreachable' in message or 'no route to host' in message: print('Reason: network route unavailable; try the Supabase session pooler URI.')
        elif 'timeout' in message or 'timed out' in message: print('Reason: connection timed out.')
        elif 'tenant or user not found' in message: print('Reason: database user or project not found.')
        elif 'could not connect' in message or 'connection refused' in message or 'permission denied' in message or 'socket' in message:
            print('Reason: network connection unavailable. A direct Supabase host may require IPv6; try the session pooler URI.')
        else: print('Reason: connection could not be established; check the Supabase connection details.')
