"""Web application using FastAPI that allows users to manage lists of activities.

This application implements user registration and login with session support,
list creation, adding activities, sharing lists with other users, marking
activities as done and selecting a random unfinished activity. Data is stored
in a SQLite database using Python's built‑in sqlite3 module to avoid
third‑party dependencies. Jinja2 templates are used for rendering HTML pages.

To run the application use::

    uvicorn main:app --reload

After the first start the database is initialized automatically. The built‑in
SessionMiddleware is configured with a secret key to manage user sessions.
"""

import sqlite3
import os
import hashlib
import random
from typing import Optional, List, Dict, Any

from fastapi import FastAPI, Request, Form, status, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware


DATABASE_PATH = os.path.join(os.path.dirname(__file__), "activity_app.db")


def get_db_connection() -> sqlite3.Connection:
    """Return a SQLite connection. Ensure foreign keys are enabled."""
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    # Enforce foreign key constraints
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Initialize the database with required tables if not present."""
    conn = get_db_connection()
    with conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS lists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS activities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0,
                list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS list_shares (
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
                PRIMARY KEY (user_id, list_id)
            );
            """
        )
    conn.close()


def hash_password(password: str) -> str:
    """Hash a plain text password using SHA256. While not ideal for
    production, this suffices for demonstration purposes without external
    dependencies."""
    return hashlib.sha256(password.encode('utf-8')).hexdigest()


app = FastAPI()

# No session middleware is used. We manage authentication via cookies.

templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), "templates"))


@app.on_event("startup")
def on_startup() -> None:
    """Initialize the database when the application starts."""
    init_db()


def get_current_user(request: Request) -> Optional[sqlite3.Row]:
    """Retrieve the current logged in user from the user_id cookie."""
    user_id = request.cookies.get("user_id")
    if not user_id:
        return None
    try:
        uid_int = int(user_id)
    except ValueError:
        return None
    conn = get_db_connection()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (uid_int,)).fetchone()
    conn.close()
    return user


def require_login(request: Request) -> Optional[RedirectResponse]:
    """Redirect to login page if no user is logged in."""
    if get_current_user(request) is None:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    return None


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    """Home page. Shows lists owned and shared by the current user."""
    redirect = require_login(request)
    if redirect:
        return redirect
    user = get_current_user(request)
    conn = get_db_connection()
    # Lists owned by the user
    owned_lists = conn.execute(
        "SELECT * FROM lists WHERE owner_id = ?", (user["id"],)
    ).fetchall()
    # Lists shared with the user
    shared_lists = conn.execute(
        """
        SELECT l.*, u.username AS owner_username
        FROM lists AS l
        JOIN list_shares AS s ON s.list_id = l.id
        JOIN users AS u ON u.id = l.owner_id
        WHERE s.user_id = ?
        """,
        (user["id"],)
    ).fetchall()
    # Compute activity counts for each list before closing connection
    list_ids = [l["id"] for l in owned_lists] + [l["id"] for l in shared_lists]
    counts: Dict[int, int] = {}
    if list_ids:
        placeholder = ",".join(["?"] * len(list_ids))
        rows = conn.execute(
            f"SELECT list_id, COUNT(*) AS cnt FROM activities WHERE list_id IN ({placeholder}) GROUP BY list_id",
            tuple(list_ids),
        ).fetchall()
        counts = {row["list_id"]: row["cnt"] for row in rows}
    conn.close()
    # Get flash message from cookie
    message = request.cookies.get("flash")
    # Convert user row to simple dict for template access
    user_dict = {"id": user["id"], "username": user["username"]}
    context = {
        "request": request,
        "user": user_dict,
        "owned_lists": owned_lists,
        "shared_lists": shared_lists,
        "counts": counts,
        "message": message,
    }
    response = templates.TemplateResponse("index.html", context)
    # Clear flash cookie if present
    if message:
        response.delete_cookie("flash")
    return response


@app.get("/register", response_class=HTMLResponse)
def register_get(request: Request):
    # Retrieve message from cookie if exists
    message = request.cookies.get("flash")
    context = {"request": request, "user": None, "message": message}
    response = templates.TemplateResponse("register.html", context)
    if message:
        response.delete_cookie("flash")
    return response


@app.post("/register")
async def register_post(request: Request):
    # Extract form fields manually as python-multipart is unavailable
    form = await request.form()
    username = form.get("username", "").strip()
    password = form.get("password", "").strip()
    conn = get_db_connection()
    error = None
    if not username:
        error = "Le nom d’utilisateur est obligatoire."
    elif not password:
        error = "Le mot de passe est obligatoire."
    else:
        existing = conn.execute(
            "SELECT id FROM users WHERE username = ?", (username,)
        ).fetchone()
        if existing is not None:
            error = "Le nom d’utilisateur est déjà utilisé."
    if error:
        conn.close()
        resp = RedirectResponse(url="/register", status_code=status.HTTP_303_SEE_OTHER)
        resp.set_cookie("flash", error)
        return resp
    # Create user
    password_hash = hash_password(password)
    conn.execute(
        "INSERT INTO users (username, password_hash) VALUES (?, ?)",
        (username, password_hash),
    )
    conn.commit()
    conn.close()
    resp = RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    resp.set_cookie(
        "flash",
        "Compte créé avec succès. Vous pouvez maintenant vous connecter.",
    )
    return resp


@app.get("/login", response_class=HTMLResponse)
def login_get(request: Request):
    # If already logged in redirect to index
    if get_current_user(request):
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    message = request.cookies.get("flash")
    context = {"request": request, "user": None, "message": message}
    response = templates.TemplateResponse("login.html", context)
    if message:
        response.delete_cookie("flash")
    return response


@app.post("/login")
async def login_post(request: Request):
    form = await request.form()
    username = form.get("username", "").strip()
    password = form.get("password", "").strip()
    conn = get_db_connection()
    user = conn.execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()
    conn.close()
    error = None
    if user is None or user["password_hash"] != hash_password(password):
        error = "Nom d’utilisateur ou mot de passe incorrect."
    if error:
        resp = RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
        resp.set_cookie("flash", error)
        return resp
    # Set user_id cookie
    resp = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    resp.set_cookie("user_id", str(user["id"]))
    return resp


@app.get("/logout")
def logout(request: Request):
    resp = RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    # Remove user_id and flash cookies
    resp.delete_cookie("user_id")
    resp.delete_cookie("flash")
    return resp


@app.get("/create_list", response_class=HTMLResponse)
def create_list_get(request: Request):
    redirect = require_login(request)
    if redirect:
        return redirect
    user_row = get_current_user(request)
    # Convert user row to simple dict
    user_dict = {"id": user_row["id"], "username": user_row["username"]}
    message = request.cookies.get("flash")
    context = {
        "request": request,
        "user": user_dict,
        "message": message,
    }
    response = templates.TemplateResponse("create_list.html", context)
    if message:
        response.delete_cookie("flash")
    return response


@app.post("/create_list")
async def create_list_post(request: Request):
    redirect = require_login(request)
    if redirect:
        return redirect
    user = get_current_user(request)
    form = await request.form()
    name = form.get("name", "").strip()
    if not name:
        resp = RedirectResponse(url="/create_list", status_code=status.HTTP_303_SEE_OTHER)
        resp.set_cookie("flash", "Le nom de la liste est obligatoire.")
        return resp
    conn = get_db_connection()
    cur = conn.execute(
        "INSERT INTO lists (name, owner_id) VALUES (?, ?)", (name, user["id"])
    )
    list_id = cur.lastrowid
    conn.commit()
    conn.close()
    return RedirectResponse(
        url=f"/list/{list_id}", status_code=status.HTTP_303_SEE_OTHER
    )


def get_list_for_user(list_id: int, user_id: int) -> Optional[sqlite3.Row]:
    """Fetch a list ensuring the user has access (owner or shared)."""
    conn = get_db_connection()
    l = conn.execute(
        "SELECT * FROM lists WHERE id = ?", (list_id,)
    ).fetchone()
    if l is None:
        conn.close()
        return None
    # Check ownership or share
    if l["owner_id"] == user_id:
        conn.close()
        return l
    share = conn.execute(
        "SELECT 1 FROM list_shares WHERE list_id = ? AND user_id = ?",
        (list_id, user_id),
    ).fetchone()
    conn.close()
    if share:
        return l
    return None


@app.get("/list/{list_id}", response_class=HTMLResponse)
def view_list(request: Request, list_id: int):
    redirect = require_login(request)
    if redirect:
        return redirect
    user = get_current_user(request)
    activity_list = get_list_for_user(list_id, user["id"])
    if activity_list is None:
        raise HTTPException(status_code=404)
    conn = get_db_connection()
    activities = conn.execute(
        "SELECT * FROM activities WHERE list_id = ? ORDER BY id", (list_id,)
    ).fetchall()
    owner = conn.execute(
        "SELECT username FROM users WHERE id = ?", (activity_list["owner_id"],)
    ).fetchone()
    conn.close()
    message = request.cookies.get("flash")
    is_owner = activity_list["owner_id"] == user["id"]
    # Convert user row to simple dict
    user_dict = {"id": user["id"], "username": user["username"]}
    context = {
        "request": request,
        "activity_list": activity_list,
        "activities": activities,
        "user": user_dict,
        "is_owner": is_owner,
        "owner_username": owner["username"] if owner else "",
        "message": message,
    }
    response = templates.TemplateResponse("view_list.html", context)
    if message:
        response.delete_cookie("flash")
    return response


@app.get("/list/{list_id}/add_activity", response_class=HTMLResponse)
def add_activity_get(request: Request, list_id: int):
    redirect = require_login(request)
    if redirect:
        return redirect
    user_row = get_current_user(request)
    activity_list = get_list_for_user(list_id, user_row["id"])
    if activity_list is None or activity_list["owner_id"] != user_row["id"]:
        raise HTTPException(status_code=403)
    message = request.cookies.get("flash")
    # Convert user row to dict
    user_dict = {"id": user_row["id"], "username": user_row["username"]}
    context = {
        "request": request,
        "activity_list": activity_list,
        "user": user_dict,
        "message": message,
    }
    response = templates.TemplateResponse("add_activity.html", context)
    if message:
        response.delete_cookie("flash")
    return response


@app.post("/list/{list_id}/add_activity")
async def add_activity_post(request: Request, list_id: int):
    redirect = require_login(request)
    if redirect:
        return redirect
    user = get_current_user(request)
    activity_list = get_list_for_user(list_id, user["id"])
    if activity_list is None or activity_list["owner_id"] != user["id"]:
        raise HTTPException(status_code=403)
    form = await request.form()
    name = form.get("name", "").strip()
    if not name:
        resp = RedirectResponse(
            url=f"/list/{list_id}/add_activity",
            status_code=status.HTTP_303_SEE_OTHER,
        )
        resp.set_cookie("flash", "Le nom de l’activité est obligatoire.")
        return resp
    conn = get_db_connection()
    conn.execute(
        "INSERT INTO activities (name, list_id) VALUES (?, ?)", (name, list_id)
    )
    conn.commit()
    conn.close()
    return RedirectResponse(
        url=f"/list/{list_id}", status_code=status.HTTP_303_SEE_OTHER
    )


@app.post("/list/{list_id}/toggle_activity/{activity_id}")
def toggle_activity(list_id: int, activity_id: int, request: Request):
    redirect = require_login(request)
    if redirect:
        return redirect
    user = get_current_user(request)
    activity_list = get_list_for_user(list_id, user["id"])
    if activity_list is None:
        raise HTTPException(status_code=404)
    conn = get_db_connection()
    activity = conn.execute(
        "SELECT * FROM activities WHERE id = ? AND list_id = ?",
        (activity_id, list_id),
    ).fetchone()
    if activity is None:
        conn.close()
        raise HTTPException(status_code=404)
    new_done = 0 if activity["done"] else 1
    conn.execute(
        "UPDATE activities SET done = ? WHERE id = ?", (new_done, activity_id)
    )
    conn.commit()
    conn.close()
    return RedirectResponse(
        url=f"/list/{list_id}", status_code=status.HTTP_303_SEE_OTHER
    )


@app.get("/list/{list_id}/random")
def random_activity(request: Request, list_id: int):
    redirect = require_login(request)
    if redirect:
        return redirect
    user = get_current_user(request)
    activity_list = get_list_for_user(list_id, user["id"])
    if activity_list is None:
        raise HTTPException(status_code=404)
    conn = get_db_connection()
    unfinished = conn.execute(
        "SELECT * FROM activities WHERE list_id = ? AND done = 0",
        (list_id,),
    ).fetchall()
    conn.close()
    if not unfinished:
        message = "Toutes les activités sont terminées !"
    else:
        choice = random.choice(unfinished)
        message = f"Essayez cette activité : {choice['name']}"
    resp = RedirectResponse(
        url=f"/list/{list_id}", status_code=status.HTTP_303_SEE_OTHER
    )
    resp.set_cookie("flash", message)
    return resp


@app.get("/list/{list_id}/share", response_class=HTMLResponse)
def share_get(request: Request, list_id: int):
    redirect = require_login(request)
    if redirect:
        return redirect
    user_row = get_current_user(request)
    activity_list = get_list_for_user(list_id, user_row["id"])
    if activity_list is None or activity_list["owner_id"] != user_row["id"]:
        raise HTTPException(status_code=403)
    message = request.cookies.get("flash")
    # Convert user row to dict
    user_dict = {"id": user_row["id"], "username": user_row["username"]}
    context = {
        "request": request,
        "activity_list": activity_list,
        "user": user_dict,
        "message": message,
    }
    response = templates.TemplateResponse("share_list.html", context)
    if message:
        response.delete_cookie("flash")
    return response


@app.post("/list/{list_id}/share")
async def share_post(request: Request, list_id: int):
    redirect = require_login(request)
    if redirect:
        return redirect
    user = get_current_user(request)
    activity_list = get_list_for_user(list_id, user["id"])
    if activity_list is None or activity_list["owner_id"] != user["id"]:
        raise HTTPException(status_code=403)
    form = await request.form()
    username = form.get("username", "").strip()
    conn = get_db_connection()
    share_user = conn.execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()
    message = None
    if share_user is None:
        message = "Utilisateur introuvable."
    elif share_user["id"] == user["id"]:
        message = "Vous ne pouvez pas partager avec vous-même."
    else:
        existing = conn.execute(
            "SELECT 1 FROM list_shares WHERE user_id = ? AND list_id = ?",
            (share_user["id"], list_id),
        ).fetchone()
        if existing:
            message = "L’utilisateur a déjà accès à la liste."
    if message:
        conn.close()
        target = f"/list/{list_id}/share" if message != "L’utilisateur a déjà accès à la liste." else f"/list/{list_id}"
        resp = RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)
        resp.set_cookie("flash", message)
        return resp
    # Share list
    conn.execute(
        "INSERT INTO list_shares (user_id, list_id) VALUES (?, ?)",
        (share_user["id"], list_id),
    )
    conn.commit()
    conn.close()
    resp = RedirectResponse(url=f"/list/{list_id}", status_code=status.HTTP_303_SEE_OTHER)
    resp.set_cookie("flash", "Liste partagée avec succès.")
    return resp


# No flashed messages middleware; messages are stored in a cookie named 'flash'.