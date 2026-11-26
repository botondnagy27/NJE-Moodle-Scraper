import base64
import json
import os
import random
import re
import sys
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlparse

import requests

import config

MOODLE_URL = config.MOODLE_URL.rstrip("/")
DOWNLOAD_DIR = config.DOWNLOAD_DIR
STATE_FILE = config.STATE_FILE
TOKEN_FILE = getattr(config, "TOKEN_FILE", "token.txt")
DEBUG = getattr(config, "DEBUG", False)
TIMEOUT = 60

TOKEN = None


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
def extract_token(text):
    """Get the real 32-char token from a moodlemobile://token=... line (or just its base64 part)"""
    try:
        raw = text.split("token=")[-1].strip()
        raw = unquote(raw)
        raw = re.sub(r"[^A-Za-z0-9+/=]", "", raw)
        raw += "=" * (-len(raw) % 4)
        parts = base64.b64decode(raw).decode(errors="replace").split(":::")
        if len(parts) < 2:
            return None
        candidate = parts[1].strip()
        cleaned = re.sub(r"[^0-9a-f]", "", candidate.lower())
        return cleaned if len(cleaned) == 32 else candidate
    except Exception:
        return None


def token_valid(token):
    """Check the token against the site"""
    try:
        r = requests.get(
            f"{MOODLE_URL}/webservice/rest/server.php",
            params={
                "wstoken": token,
                "wsfunction": "core_webservice_get_site_info",
                "moodlewsrestformat": "json",
            },
            timeout=TIMEOUT,
        )
        data = r.json()
        return isinstance(data, dict) and "userid" in data
    except Exception:
        return False


class FormParser(HTMLParser):
    """Collect forms and their input fields from an HTML page"""

    def __init__(self):
        super().__init__()
        self.forms = []
        self._cur = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._cur = {
                "action": a.get("action", ""),
                "method": (a.get("method") or "get").lower(),
                "fields": {},
            }
            self.forms.append(self._cur)
        elif tag == "input" and self._cur is not None and a.get("name"):
            if (a.get("type") or "text").lower() not in (
                "submit", "button", "image", "checkbox", "radio",
            ):
                self._cur["fields"][a["name"]] = a.get("value", "")

    def handle_endtag(self, tag):
        if tag == "form":
            self._cur = None


def sso_login(username, password):
    """
    Do what the browser does: open launch.php, log in on whatever login page we
    get redirected to (university SSO or Moodle's own form), follow the SAML
    auto-submit forms, and catch the moodlemobile://token=... redirect.
    """
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0 (X11; Linux x86_64) moodle-scraper"
    passport = random.randint(1000, 99999)
    start = (
        f"{MOODLE_URL}/admin/tool/mobile/launch.php"
        f"?service=moodle_mobile_app&passport={passport}&urlscheme=moodlemobile"
    )

    def short(u):
        p = urlparse(u)
        return f"{p.netloc}{p.path}"

    posted_login = False
    try:
        resp = s.get(start, allow_redirects=False, timeout=TIMEOUT)
        for _ in range(30):
            loc = resp.headers.get("Location", "")
            if loc.startswith("moodlemobile://"):
                return extract_token(loc)

            if resp.is_redirect:
                nxt = urljoin(resp.url, loc)
                if DEBUG:
                    print(f"   ↪ redirect: {short(nxt)}")
                resp = s.get(nxt, allow_redirects=False, timeout=TIMEOUT)
                continue

            m = re.search(r"moodlemobile://token=[^\"'<>\s]+", resp.text)
            if m:
                return extract_token(m.group(0))

            parser = FormParser()
            parser.feed(resp.text)
            if not parser.forms:
                if DEBUG:
                    print(f"   ✖ no form on {short(resp.url)} (status {resp.status_code})")
                return None

            # Prefer the login form, then the SAML auto-submit form
            form = next((f for f in parser.forms if "password" in f["fields"]), None)
            if form is None:
                form = next(
                    (f for f in parser.forms if "SAMLResponse" in f["fields"]),
                    parser.forms[0],
                )

            fields = dict(form["fields"])
            if "password" in fields:
                if posted_login:
                    print("   ✖ The login page came back again - wrong username/password?")
                    return None
                fields["username"] = username
                fields["password"] = password
                posted_login = True
                if DEBUG:
                    print(f"   🔐 submitting login form on {short(resp.url)}")
            elif DEBUG:
                print(f"   📨 submitting form on {short(resp.url)}")

            action = urljoin(resp.url, form["action"])
            if form["method"] == "post":
                resp = s.post(action, data=fields, allow_redirects=False, timeout=TIMEOUT)
            else:
                resp = s.get(action, params=fields, allow_redirects=False, timeout=TIMEOUT)
    except Exception as e:
        print(f"   ✖ Login flow error: {e}")
    return None


def get_token_classic(username, password):
    """Old-style token.php login (only works for accounts with a local Moodle password)"""
    try:
        r = requests.get(
            f"{MOODLE_URL}/login/token.php",
            params={"username": username, "password": password, "service": "moodle_mobile_app"},
            timeout=TIMEOUT,
        )
        data = r.json()
        if "token" in data:
            return data["token"]
        print(f"   ✖ token.php: {data.get('error') or data}")
    except Exception as e:
        print(f"   ✖ token.php failed: {e}")
    return None


def save_token(token):
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write(token)


def get_auth_token():
    """Try: config token -> saved token -> automatic login -> token.php -> paste"""
    candidates = [("config.py", getattr(config, "MOODLE_TOKEN", ""))]
    if os.path.isfile(TOKEN_FILE):
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            candidates.append(("saved token", f.read().strip()))

    for label, tok in candidates:
        if not tok:
            continue
        if token_valid(tok):
            print(f"✅ Using token from {label}")
            return tok
        print(f"⚠️  Token from {label} is invalid or expired")

    username = getattr(config, "MOODLE_USERNAME", "")
    password = getattr(config, "MOODLE_PASSWORD", "")
    if username and password:
        print("🔐 Logging in automatically (same flow as the browser)...")
        tok = sso_login(username, password)
        if tok and token_valid(tok):
            print("✅ Login successful, token saved")
            save_token(tok)
            return tok

        print("🔐 Trying classic token.php login...")
        tok = get_token_classic(username, password)
        if tok and token_valid(tok):
            print("✅ Login successful, token saved")
            save_token(tok)
            return tok
    else:
        print("⚠️  No MOODLE_USERNAME / MOODLE_PASSWORD in config.py")

    if sys.stdin.isatty():
        print("\nPaste the moodlemobile://token=... line from the browser (Enter to cancel):")
        line = input("> ").strip()
        if line:
            tok = extract_token(line)
            if tok and token_valid(tok):
                print("✅ Token accepted and saved")
                save_token(tok)
                return tok
            print("❌ That token is not valid")
    return None


# ---------------------------------------------------------------------------
# Moodle API
# ---------------------------------------------------------------------------
def call_moodle_api(function, params=None):
    """Call Moodle Web Service API"""
    p = dict(params or {})
    p.update({"wstoken": TOKEN, "wsfunction": function, "moodlewsrestformat": "json"})
    r = requests.get(f"{MOODLE_URL}/webservice/rest/server.php", params=p, timeout=TIMEOUT)
    data = r.json()
    if isinstance(data, dict) and "exception" in data:
        raise RuntimeError(f"{function}: {data.get('errorcode')} - {data.get('message')}")
    return data


def get_enrolled_courses():
    user_info = call_moodle_api("core_webservice_get_site_info")
    return call_moodle_api("core_enrol_get_users_courses", {"userid": user_info["userid"]})


def get_course_contents(course_id):
    return call_moodle_api("core_course_get_contents", {"courseid": course_id})


def download_file(file_url, file_path):
    """Download a file from Moodle (token added as parameter)"""
    try:
        r = requests.get(file_url, params={"token": TOKEN}, stream=True, timeout=TIMEOUT)
        if r.status_code != 200:
            return False
        # Moodle answers 200 + JSON on errors
        if "application/json" in r.headers.get("Content-Type", "") and not file_path.lower().endswith(".json"):
            return False
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        tmp = file_path + ".part"
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=8192):
                f.write(chunk)
        os.replace(tmp, file_path)
        return True
    except Exception as e:
        print(f"  ❌ Download error: {e}")
        return False


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


def clean_state(state):
    """Remove file entries whose files no longer exist on disk"""
    cleaned = {}
    removed = 0
    for key, value in state.items():
        if isinstance(value, dict) and "path" in value and not os.path.isfile(value["path"]):
            removed += 1
            print(f"  🗑️  Removed missing file from state: {value['path']}")
        else:
            cleaned[key] = value
    if removed:
        print(f"📊 Cleaned {removed} missing files from state\n")
    return cleaned


def safe(name, default="unnamed", limit=100):
    """Make a string safe to use as a file/folder name on Windows and Linux"""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "").strip(" .")
    return name[:limit] or default


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    global TOKEN

    print("🔑 Authenticating...")
    TOKEN = get_auth_token()
    if not TOKEN:
        print("❌ Failed to authenticate. Check your credentials in config.py")
        return

    print("🔍 Checking for new Moodle content...")
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)

    state = clean_state(load_state())
    if not state:
        print("📦 First run - downloading all content")

    new_items = []
    redownloaded_items = []
    updated_items = []

    for course in get_enrolled_courses():
        course_id = course["id"]
        course_name = course["fullname"]
        print(f"\n📚 Course: {course_name}")

        try:
            contents = get_course_contents(course_id)
        except Exception as e:
            print(f"  ❌ Could not read course: {e}")
            continue

        for section in contents:
            section_name = section.get("name") or "Section"

            for module in section.get("modules", []):
                module_id = module["id"]
                module_name = module["name"]
                module_type = module["modname"]

                module_key = f"{course_id}_{module_id}"
                if module_key not in state:
                    new_items.append(
                        {
                            "course": course_name,
                            "section": section_name,
                            "name": module_name,
                            "type": module_type,
                        }
                    )

                for content in module.get("contents", []):
                    if content.get("type") != "file":
                        continue

                    file_name = content["filename"]
                    file_url = content["fileurl"]
                    modified = content.get("timemodified", 0)

                    # Folder layout: course / section / [module] / [subfolders] / file
                    # (pages, books and folders get their own subfolder so that
                    # several "index.html" files don't overwrite each other)
                    path_parts = [DOWNLOAD_DIR, safe(course_name), safe(section_name)]
                    if module_type != "resource":
                        path_parts.append(safe(module_name))
                    sub = (content.get("filepath") or "/").strip("/")
                    path_parts += [safe(p) for p in sub.split("/") if p]
                    file_path = os.path.join(*path_parts, safe(file_name, limit=180))

                    file_key = f"{module_key}_{file_name}"
                    entry = state.get(file_key)
                    on_disk = os.path.isfile(file_path)

                    changed = bool(entry) and entry.get("modified") not in (None, modified)
                    if on_disk and entry and not changed:
                        continue

                    if entry and not on_disk:
                        print(f"  🔄 Re-downloading deleted file: {file_name}")
                        redownloaded_items.append(file_name)
                    elif changed:
                        print(f"  ♻️  Updated on Moodle: {file_name}")
                        updated_items.append(file_name)
                    else:
                        print(f"  ⬇️  Downloading: {file_name}")

                    if download_file(file_url, file_path):
                        state[file_key] = {
                            "path": file_path,
                            "downloaded": datetime.now().isoformat(),
                            "modified": modified,
                            "course": course_name,
                            "module": module_name,
                        }
                        print(f"  ✅ Saved to {file_path}")
                    else:
                        print("  ❌ Failed to download")

                if module_key not in state:
                    state[module_key] = datetime.now().isoformat()

        save_state(state)  # save after every course, so a crash loses nothing

    save_state(state)

    print("\n" + "=" * 50)

    if redownloaded_items:
        print(f"🔄 Re-downloaded {len(redownloaded_items)} deleted files:")
        for item in redownloaded_items:
            print(f"  • {item}")
        print()

    if updated_items:
        print(f"♻️  Updated {len(updated_items)} changed files:")
        for item in updated_items:
            print(f"  • {item}")
        print()

    if new_items:
        print(f"📬 Found {len(new_items)} new items:")
        for item in new_items:
            print(f"  • [{item['type']}] {item['name']} in {item['course']}")
    elif not redownloaded_items and not updated_items:
        print("✅ No new content found")

    print(f"\n💾 Downloads saved to: {DOWNLOAD_DIR}/")


if __name__ == "__main__":
    main()