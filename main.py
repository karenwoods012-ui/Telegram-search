import os
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.tl.functions.contacts import SearchRequest
from telethon.tl.functions.messages import SearchGlobalRequest
from telethon.tl.types import InputMessagesFilterEmpty, InputPeerEmpty

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
SESSION_STRING = os.environ["SESSION_STRING"]
client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)

@app.on_event("startup")
async def startup():
    await client.connect()

@app.get("/")
async def home():
    return {"status": "ok", "message": "Telegram Search API is running"}

def media_type(msg):
    if getattr(msg, "video", None):
        return "video"
    if getattr(msg, "photo", None):
        return "photo"
    if getattr(msg, "gif", None):
        return "gif"
    if getattr(msg, "document", None):
        return "document"
    if getattr(msg, "media", None):
        return "media"
    return None

@app.get("/search")
async def search(q: str = Query(...)):
    if not client.is_connected():
        await client.connect()

    result = await client(SearchRequest(q=q, limit=20))
    results = []
    for chat in result.chats:
        username = getattr(chat, "username", None)
        results.append({
            "title": getattr(chat, "title", "Unknown"),
            "username": username,
            "participants": getattr(chat, "participants_count", None),
            "type": type(chat).__name__,
            "link": f"https://t.me/{username}" if username else None
        })
    for user in result.users:
        username = getattr(user, "username", None)
        if username:
            results.append({
                "title": f"{user.first_name or ''} {user.last_name or ''}".strip(),
                "username": username,
                "participants": None,
                "type": "User",
                "link": f"https://t.me/{username}"
            })

    posts = []
    seen = set()

    def add_post(msg, title, username):
        text = getattr(msg, "message", None) or ""
        mtype = media_type(msg)
        if not text and not mtype:
            return
        link = f"https://t.me/{username}/{msg.id}" if username else None
        if link in seen:
            return
        seen.add(link)
        posts.append({
            "text": text[:500],
            "date": str(msg.date),
            "chat_title": title or "Unknown",
            "username": username,
            "views": getattr(msg, "views", None),
            "has_media": bool(mtype),
            "media_type": mtype,
            "link": link
        })

    # 1. Global text search
    try:
        msg_result = await client(SearchGlobalRequest(
            q=q, filter=InputMessagesFilterEmpty(),
            min_date=None, max_date=None, offset_rate=0,
            offset_peer=InputPeerEmpty(), offset_id=0, limit=20
        ))
        chats_by_id = {c.id: c for c in msg_result.chats}
        users_by_id = {u.id: u for u in msg_result.users}
        for msg in msg_result.messages:
            peer = msg.peer_id
            chat_id = getattr(peer, "channel_id", None) or getattr(peer, "chat_id", None) or getattr(peer, "user_id", None)
            chat = chats_by_id.get(chat_id) or users_by_id.get(chat_id)
            title = getattr(chat, "title", None) if chat else None
            username = getattr(chat, "username", None) if chat else None
            add_post(msg, title, username)
    except Exception as e:
        print("global search error", e)

    # 2. Recent posts from top matching channels/groups, includes no-caption videos
    for chat in result.chats[:5]:
        username = getattr(chat, "username", None)
        if not username:
            continue
        try:
            async for msg in client.iter_messages(username, limit=10):
                add_post(msg, getattr(chat, "title", None), username)
        except Exception as e:
            print("channel posts error", username, e)

    return {"query": q, "results": results, "posts": posts[:30]}
@app.get("/channel/{username}")
async def channel(username: str):
    if not client.is_connected():
        await client.connect()
    try:
        entity = await client.get_entity(username)
    except Exception:
        return {"error": "Channel not found", "posts": []}

    posts = []
    async for msg in client.iter_messages(entity, limit=30):
        text = getattr(msg, "message", None) or ""
        mtype = media_type(msg)
        if not text and not mtype:
            continue
        posts.append({
            "id": msg.id,
            "text": text[:1000],
            "date": str(msg.date),
            "chat_title": getattr(entity, "title", username),
            "username": username,
            "views": getattr(msg, "views", None),
            "has_media": bool(mtype),
            "media_type": mtype,
            "link": None
        })

    return {
        "title": getattr(entity, "title", username),
        "username": username,
        "participants": getattr(entity, "participants_count", None),
        "posts": posts
    }
@app.get("/media/{username}/{message_id}")
async def media(username: str, message_id: int):
    from fastapi.responses import StreamingResponse
    from fastapi import HTTPException
    if not client.is_connected():
        await client.connect()
    try:
        entity = await client.get_entity(username)
        msg = await client.get_messages(entity, ids=message_id)
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    if not msg or not msg.media:
        raise HTTPException(status_code=404, detail="No media")

    mime = "application/octet-stream"
    doc = getattr(msg, "document", None)
    if doc and getattr(doc, "mime_type", None):
        mime = doc.mime_type
    elif getattr(msg, "photo", None):
        mime = "image/jpeg"

    async def gen():
        async for chunk in client.iter_download(msg.media, chunk_size=512*1024):
            yield chunk

    return StreamingResponse(gen(), media_type=mime, headers={"Content-Disposition": "inline"})
@app.get("/download/{username}/{message_id}")
async def download(username: str, message_id: int):
    from fastapi.responses import StreamingResponse
    from fastapi import HTTPException
    import mimetypes
    if not client.is_connected():
        await client.connect()
    try:
        entity = await client.get_entity(username)
        msg = await client.get_messages(entity, ids=message_id)
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    if not msg or not msg.media:
        raise HTTPException(status_code=404, detail="No media")

    mime = "application/octet-stream"
    doc = getattr(msg, "document", None)
    if doc and getattr(doc, "mime_type", None):
        mime = doc.mime_type
    elif getattr(msg, "photo", None):
        mime = "image/jpeg"
    ext = mimetypes.guess_extension(mime) or ""
    filename = f"telegram_{username}_{message_id}{ext}"

    async def gen():
        async for chunk in client.iter_download(msg.media, chunk_size=512*1024):
            yield chunk

    return StreamingResponse(gen(), media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="{filename}"'
    })
from fastapi.responses import StreamingResponse
import io

@app.get("/download-old")
async def download_media(username: str, message_id: int):
    try:
        entity = await client.get_entity(username)
        message = await client.get_messages(entity, ids=message_id)

        if not message or not message.media:
            return {"error": "No media found in this message"}

        file_bytes = await client.download_media(message, file=bytes)

        if not file_bytes:
            return {"error": "Download failed"}

        # Detect file type
        filename = "telegram_media"
        media_type = "application/octet-stream"

        if message.video:
            filename = f"video_{message_id}.mp4"
            media_type = "video/mp4"
        elif message.photo:
            filename = f"photo_{message_id}.jpg"
            media_type = "image/jpeg"
        elif message.audio:
            filename = f"audio_{message_id}.mp3"
            media_type = "audio/mpeg"
        elif message.document:
            filename = f"file_{message_id}"
            media_type = message.document.mime_type or media_type

        return StreamingResponse(
            io.BytesIO(file_bytes),
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )
    except Exception as e:
        return {"error": str(e)}
from fastapi.responses import StreamingResponse, Response

async def get_msg(username, message_id):
    entity = await client.get_entity(username)
    return await client.get_messages(entity, ids=message_id)

@app.get("/preview")
async def preview(username: str, message_id: int):
    try:
        message = await get_msg(username, message_id)
        if not message or not message.media:
            return Response(status_code=404)
        # thumbnail only, fast
        thumb = await client.download_media(message, file=bytes, thumb=0)
        if not thumb:
            # photo has no thumb, use small photo itself
            thumb = await client.download_media(message, file=bytes) if message.photo else None
        if not thumb:
            return Response(status_code=404)
        return Response(content=thumb, media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=86400"})
    except Exception:
        return Response(status_code=404)

@app.get("/media")
async def media_stream(username: str, message_id: int):
    message = await get_msg(username, message_id)
    if not message or not message.media:
        return {"error": "No media found"}
    media_type = "video/mp4" if (message.video or message.gif) else "image/jpeg" if message.photo else "application/octet-stream"
    async def stream():
        async for chunk in client.iter_download(message.media, chunk_size=512*1024):
            yield chunk
    return StreamingResponse(stream(), media_type=media_type,
        headers={"Content-Disposition": "inline", "Cache-Control": "public, max-age=3600"})

@app.get("/download")
async def download_media(username: str, message_id: int):
    message = await get_msg(username, message_id)
    if not message or not message.media:
        return {"error": "No media found"}
    filename = f"video_{message_id}.mp4" if message.video else f"photo_{message_id}.jpg" if message.photo else f"file_{message_id}"
    media_type = "video/mp4" if message.video else "image/jpeg" if message.photo else "application/octet-stream"
    async def stream():
        async for chunk in client.iter_download(message.media, chunk_size=512*1024):
            yield chunk
    return StreamingResponse(stream(), media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})
