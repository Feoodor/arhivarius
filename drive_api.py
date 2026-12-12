"""Доступ к Google Drive API (официальная библиотека Google).

Ключ приложения: D:/ArchivariusData/secrets/client_secret.json (скачан из Google Cloud Console, тип «Приложение для компьютера»).
Токен после первого входа: D:/ArchivariusData/secrets/token.json. Ни ключ, ни токен не кладутся на Диск.
  python drive_api.py            – первый вход (откроется браузер) и проверка: список общих дисков
"""
import os
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from config import SECRETS
SCOPES = ["https://www.googleapis.com/auth/drive"]


def service():
    tok = os.path.join(SECRETS, "token.json")
    creds = Credentials.from_authorized_user_file(tok, SCOPES) if os.path.exists(tok) else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(os.path.join(SECRETS, "client_secret.json"), SCOPES)
            creds = flow.run_local_server(port=0)
        open(tok, "w").write(creds.to_json())
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def shortcut(svc, target_id, parent_id, name):
    """Настоящий ярлык Google Диска: работает в браузере, на телефоне и в Проводнике."""
    return svc.files().create(supportsAllDrives=True, fields="id,name", body={
        "name": name, "mimeType": "application/vnd.google-apps.shortcut", "parents": [parent_id],
        "shortcutDetails": {"targetId": target_id}}).execute()


def set_description(svc, file_id, text):
    return svc.files().update(fileId=file_id, supportsAllDrives=True, fields="id", body={"description": text}).execute()


def move(svc, file_id, new_parent_id, new_name=None):
    """Перенос с сохранением ID (в том числе между общими дисками)."""
    f = svc.files().get(fileId=file_id, supportsAllDrives=True, fields="parents").execute()
    body = {"name": new_name} if new_name else {}
    return svc.files().update(fileId=file_id, supportsAllDrives=True, addParents=new_parent_id,
                              removeParents=",".join(f.get("parents", [])), body=body, fields="id,name,parents,driveId").execute()


_DRIVES = {}


def resolve(svc, path):
    """ID папки или файла по пути «Общий диск/папка/…/имя» (как в Проводнике под «Общие диски»)."""
    if not _DRIVES:
        for d in svc.drives().list(pageSize=100).execute().get("drives", []):
            _DRIVES[d["name"]] = d["id"]
    parts = [x for x in path.replace("\\", "/").split("/") if x]
    cur = _DRIVES[parts[0]]
    for name in parts[1:]:
        q = "'%s' in parents and name = '%s' and trashed = false" % (cur, name.replace("\\", "\\\\").replace("'", "\\'"))
        fs = svc.files().list(q=q, fields="files(id)", supportsAllDrives=True, includeItemsFromAllDrives=True,
                              corpora="drive", driveId=_DRIVES[parts[0]]).execute()["files"]
        if not fs:
            raise FileNotFoundError(path)
        cur = fs[0]["id"]
    return cur


if __name__ == "__main__":
    s = service()
    for d in s.drives().list(pageSize=50).execute().get("drives", []):
        print(d["id"], d["name"])
