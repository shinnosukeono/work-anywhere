"""Binary responses for explicitly bound assets, never arbitrary filesystem paths."""
import re
import sqlite3
from urllib.parse import quote
from attachment_store import AttachmentError

ASSET_ROUTE=re.compile(r'/threads/([0-9a-f-]{36})/attachments/([0-9a-f]{32})')

def send_binary(handler,body,mime,disposition=None,status=200,*,headers=()):
    handler.send_response(status)
    handler.send_header('Content-Type',mime)
    handler.send_header('Content-Length',str(len(body)))
    handler.send_header('Cache-Control','no-store')
    handler.send_header('X-Content-Type-Options','nosniff')
    if disposition:handler.send_header('Content-Disposition',disposition)
    for name,value in headers:handler.send_header(name,value)
    handler.end_headers()
    handler.wfile.write(body)

def serve_asset(handler,path,store,thread_exists,*,provider=None,resolve_job=None):
    match=ASSET_ROUTE.fullmatch(path)
    if not match:return False
    thread_id,asset_id=match.groups()
    if not thread_exists(thread_id):
        handler.send_json(404,{'error':'会话不存在或不可访问'});return True
    try:
        metadata,raw=store.read(thread_id,asset_id,**({'provider':provider,'resolve_job':resolve_job} if provider is not None else {}))
        image=metadata['kind']=='image'
        mime=metadata['mime_type'] if image else 'application/octet-stream'
        disposition=('inline' if image else 'attachment')+"; filename*=UTF-8''"+quote(metadata['name'],safe='')
        send_binary(handler,raw,mime,disposition)
    except AttachmentError as error:handler.send_json(error.status,{'error':str(error)})
    except (OSError,sqlite3.Error):handler.send_json(503,{'error':'附件存储暂不可用，请稍后重试'})
    return True
