"""
Study Assistant - single file version.
Run:  pip install flask pypdf   then   python app.py
Open http://127.0.0.1:5000. Database is created automatically.
For AI features put your Gemini key in gemini_key.txt next to this file.
"""
import json
import os
import re
import sqlite3
import unicodedata
from urllib.parse import urlparse
import urllib.error
import urllib.request
from collections import Counter
from datetime import date, timedelta
from functools import wraps

from jinja2 import DictLoader
from flask import (Response, Flask, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "study_assistant.db")
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
ALLOWED = {"txt", "pdf"}


SCHEMA = r'''CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    daily_goal_mins INTEGER NOT NULL DEFAULT 120,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS user_preferences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE,
    theme TEXT DEFAULT 'slate-indigo',
    default_quiz_difficulty TEXT DEFAULT 'medium',
    notifications_enabled INTEGER DEFAULT 1,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    file_type TEXT NOT NULL,
    file_path TEXT,
    word_count INTEGER DEFAULT 0,
    raw_text TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    note_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    summary_text TEXT NOT NULL,
    sentence_count INTEGER DEFAULT 0,
    compression_ratio REAL DEFAULT 0.0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (note_id) REFERENCES notes(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS key_concepts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    note_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    term TEXT NOT NULL,
    definition TEXT NOT NULL,
    importance_score REAL DEFAULT 1.0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (note_id) REFERENCES notes(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS quizzes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    note_id INTEGER,
    title TEXT NOT NULL,
    difficulty TEXT DEFAULT 'medium',
    total_questions INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (note_id) REFERENCES notes(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS quiz_questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quiz_id INTEGER NOT NULL,
    question_text TEXT NOT NULL,
    option_a TEXT NOT NULL,
    option_b TEXT NOT NULL,
    option_c TEXT NOT NULL,
    option_d TEXT NOT NULL,
    correct_option TEXT NOT NULL,
    explanation TEXT,
    topic TEXT DEFAULT 'General',
    FOREIGN KEY (quiz_id) REFERENCES quizzes(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS quiz_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quiz_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    score INTEGER NOT NULL DEFAULT 0,
    total_questions INTEGER NOT NULL DEFAULT 0,
    percentage REAL NOT NULL DEFAULT 0.0,
    time_spent_seconds INTEGER DEFAULT 0,
    completed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (quiz_id) REFERENCES quizzes(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS quiz_attempt_answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    selected_option TEXT NOT NULL,
    is_correct INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (attempt_id) REFERENCES quiz_attempts(id) ON DELETE CASCADE,
    FOREIGN KEY (question_id) REFERENCES quiz_questions(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS flashcard_decks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    note_id INTEGER,
    title TEXT NOT NULL,
    description TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (note_id) REFERENCES notes(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS flashcards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deck_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    front_text TEXT NOT NULL,
    back_text TEXT NOT NULL,
    difficulty_rating TEXT DEFAULT 'medium',
    is_bookmarked INTEGER DEFAULT 0,
    review_count INTEGER DEFAULT 0,
    last_reviewed_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (deck_id) REFERENCES flashcard_decks(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS study_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    subject TEXT DEFAULT 'General',
    priority TEXT NOT NULL DEFAULT 'medium',
    estimated_mins INTEGER NOT NULL DEFAULT 45,
    deadline DATE,
    is_completed INTEGER DEFAULT 0,
    allocated_slot_mins INTEGER DEFAULT 0,
    scheduling_score REAL DEFAULT 0.0,
    completed_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);
CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_notes_user_id ON notes(user_id);
CREATE INDEX IF NOT EXISTS idx_summaries_note_id ON summaries(note_id);
CREATE INDEX IF NOT EXISTS idx_key_concepts_note_id ON key_concepts(note_id);
CREATE INDEX IF NOT EXISTS idx_quizzes_user_id ON quizzes(user_id);
CREATE INDEX IF NOT EXISTS idx_quiz_questions_quiz_id ON quiz_questions(quiz_id);
CREATE INDEX IF NOT EXISTS idx_quiz_attempts_user_id ON quiz_attempts(user_id);
CREATE INDEX IF NOT EXISTS idx_quiz_attempts_quiz_id ON quiz_attempts(quiz_id);
CREATE INDEX IF NOT EXISTS idx_quiz_attempt_answers_attempt ON quiz_attempt_answers(attempt_id);
CREATE INDEX IF NOT EXISTS idx_flashcards_deck_id ON flashcards(deck_id);
CREATE INDEX IF NOT EXISTS idx_flashcards_user_difficulty ON flashcards(user_id, difficulty_rating);
CREATE INDEX IF NOT EXISTS idx_study_tasks_user_deadline ON study_tasks(user_id, is_completed, deadline);'''

CSS = r''':root{
  --bg:#f2f4f9; --surface:#ffffff; --ink:#1a1f36; --muted:#5d6580; --line:#dde1ee;
  --indigo:#4349d1; --indigo-d:#2f34a8; --indigo-t:#e8e9fb; --amber:#f0a92e;
  --ok:#17795a; --ok-bg:#e3f4ed; --err:#b3261e; --err-bg:#fbe9e7;
  --font-head:"Bricolage Grotesque","Segoe UI",system-ui,sans-serif;
  --font-body:"Source Sans 3","Segoe UI",system-ui,sans-serif;
}
@media (prefers-color-scheme: dark){
  :root{--bg:#12152a;--surface:#1b2040;--ink:#eceefb;--muted:#a3abc9;--line:#2c3359;
    --indigo:#8a90ff;--indigo-d:#a9aeff;--indigo-t:#262b57;--ok-bg:#163a2d;--err-bg:#41201d;--ok:#6fd3ae;--err:#ff9d94}
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.55 var(--font-body)}
h1,h2,h3{font-family:var(--font-head);line-height:1.2;margin:0 0 .5rem}
h1{font-size:2rem} h2{font-size:1.3rem}
a{color:var(--indigo)}
a:focus-visible,button:focus-visible,input:focus-visible,textarea:focus-visible{outline:3px solid var(--amber);outline-offset:2px}

.topbar{display:flex;align-items:center;gap:1.25rem;padding:.75rem 1.25rem;background:var(--surface);
  border-bottom:1px solid var(--line);flex-wrap:wrap}
.brand{font:700 1.2rem var(--font-head);color:var(--ink);text-decoration:none;margin-right:auto}
.topbar nav{display:flex;gap:1rem;flex-wrap:wrap}
.topbar nav a{color:var(--muted);text-decoration:none;font-weight:600;padding:.25rem 0;border-bottom:2px solid transparent}
.topbar nav a:hover,.topbar nav a.active{color:var(--ink);border-color:var(--indigo)}
.who{color:var(--muted);font-size:.95rem}

main{max-width:960px;margin:0 auto;padding:1.5rem 1.25rem 3rem}
.flash{padding:.7rem 1rem;border-radius:8px;margin-bottom:1rem;font-weight:600}
.flash.ok{background:var(--ok-bg);color:var(--ok)} .flash.error{background:var(--err-bg);color:var(--err)}

.btn{display:inline-block;background:var(--indigo);color:#fff;border:0;border-radius:8px;padding:.65rem 1.2rem;
  font:600 1rem var(--font-body);cursor:pointer;text-decoration:none}
.btn:hover{background:var(--indigo-d)}
.btn.ghost{background:transparent;color:var(--indigo);border:1.5px solid var(--indigo)}
.btn.danger{background:transparent;color:var(--err);border:1.5px solid var(--err)}

.panel{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:1.25rem;margin-bottom:1.25rem}

.nextup{background:var(--indigo);color:#fff;border-radius:14px;padding:1.75rem;margin-bottom:1.25rem}
.nextup small{opacity:.85;font-size:.95rem}
.nextup h1{font-size:2.1rem;margin:.25rem 0 .5rem}
.nextup .meta{opacity:.9}
.nextup .btn{background:#fff;color:#2f34a8;margin-top:1rem}

.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:.75rem;margin-bottom:1.25rem}
.stat{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:.9rem 1rem}
.stat b{display:block;font:700 1.8rem var(--font-head)}
.stat span{color:var(--muted);font-size:.95rem}

.task{display:flex;justify-content:space-between;gap:1rem;padding:.7rem 0;border-top:1px solid var(--line)}
.task:first-of-type{border-top:0}
.tag{font-size:.85rem;font-weight:600;padding:.1rem .55rem;border-radius:99px;background:var(--indigo-t);color:var(--indigo-d)}
.tag.high{background:var(--amber);color:#3d2a00} .late{color:var(--err);font-weight:600}

.grid2{display:grid;grid-template-columns:1fr 1fr;gap:1.25rem}
@media(max-width:700px){.grid2{grid-template-columns:1fr}}

form.stack{display:grid;gap:1rem}
label{font-weight:600;display:block;margin-bottom:.25rem}
input[type=text],input[type=email],input[type=password],input[type=file],textarea{
  width:100%;padding:.65rem .8rem;border:1.5px solid var(--line);border-radius:8px;
  background:var(--surface);color:var(--ink);font:inherit}
textarea{min-height:160px;resize:vertical}
.hint{color:var(--muted);font-size:.92rem;margin:.25rem 0 0}

.auth{max-width:420px;margin:8vh auto}
.notelist .row{display:flex;justify-content:space-between;align-items:center;gap:1rem;
  padding:.85rem 0;border-top:1px solid var(--line)}
.notelist .row:first-child{border-top:0}
.notelist a.title{font:600 1.1rem var(--font-head);text-decoration:none;color:var(--ink)}
.muted{color:var(--muted)}
.concept{padding:.6rem 0;border-top:1px solid var(--line)}
.concept:first-child{border-top:0} .concept b{font-family:var(--font-head)}
pre.raw{white-space:pre-wrap;font:inherit;max-height:380px;overflow:auto;margin:0}
.empty{text-align:center;padding:2rem 1rem;color:var(--muted)}

form.inline{display:flex;gap:.75rem;align-items:center;flex-wrap:wrap}
select{padding:.6rem .8rem;border:1.5px solid var(--line);border-radius:8px;background:var(--surface);color:var(--ink);font:inherit}
.sr{position:absolute;left:-9999px}
.opt{display:flex;gap:.6rem;align-items:flex-start;padding:.6rem .75rem;border:1.5px solid var(--line);
  border-radius:8px;margin:.4rem 0;font-weight:400;cursor:pointer}
.opt:hover{border-color:var(--indigo)}
.opt.correct{border-color:var(--ok);background:var(--ok-bg)}
.opt.wrong{border-color:var(--err);background:var(--err-bg)}
.opt em{color:var(--muted);font-style:normal;font-size:.9rem}
.answer{margin-top:1rem;padding:1rem;border-left:4px solid var(--indigo);background:var(--indigo-t);border-radius:0 8px 8px 0}
.answer p{white-space:pre-wrap;margin:.4rem 0 0}

.fc{display:flex;flex-direction:column;justify-content:center;align-items:center;gap:.75rem;width:100%;min-height:240px;
  padding:1.5rem;background:var(--surface);color:var(--ink);border:2px solid var(--indigo);border-radius:14px;
  font:600 1.35rem/1.4 var(--font-head);text-align:center;cursor:pointer;margin-bottom:1rem}
.fc small{font:600 .85rem var(--font-body);color:var(--indigo);text-transform:uppercase;letter-spacing:.06em}
.fc em{font:400 .95rem var(--font-body);color:var(--muted);font-style:normal}
.rate{display:flex;gap:.6rem;align-items:center;flex-wrap:wrap;margin-bottom:.5rem}

.acts{display:flex;gap:.5rem;align-items:center;flex-wrap:wrap;justify-content:flex-end}
.acts form{margin:0} .acts .btn{padding:.4rem .8rem;font-size:.92rem}
.bar{height:10px;background:var(--indigo-t);border-radius:99px;overflow:hidden;margin:.25rem 0 .75rem}
.bar span{display:block;height:100%;background:var(--indigo);border-radius:99px}
input[type=number],input[type=date]{width:100%;padding:.65rem .8rem;border:1.5px solid var(--line);border-radius:8px;background:var(--surface);color:var(--ink);font:inherit}

.topic{margin-bottom:1rem}
.topic-head{display:flex;gap:.75rem;align-items:center;flex-wrap:wrap}
.bar.weak span{background:var(--amber)}
.trend{display:flex;gap:.6rem;align-items:flex-end;height:170px;padding-top:1.4rem}
.trend .col{flex:1;max-width:70px;height:100%;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;position:relative}
.trend .fill{width:100%;background:var(--indigo);border-radius:6px 6px 0 0;min-height:3px}
.trend .val{font-size:.8rem;color:var(--muted);margin-bottom:.2rem}
'''

TEMPLATES = {
    '404.html': r'''{% extends "base.html" %}
{% block content %}
<div class="panel empty"><h1>Not found</h1><p>That note doesn't exist or isn't yours.</p>
<a class="btn" href="{{ url_for('notes') }}">Back to notes</a></div>
{% endblock %}
''',
    'ask.html': r'''{% extends "base.html" %}
{% block title %}Ask my notes · Study Assistant{% endblock %}
{% block content %}
<h1>Ask my notes</h1>
<p class="muted">Ask anything. The app searches all {{ note_count }} of your notes, finds the best passages, and the AI answers from those passages only.</p>

<section class="panel">
  <form method="post" class="stack" onsubmit="var b=this.querySelector('button');b.disabled=true;b.textContent='Searching your notes...'">
    <div><label for="q">Your question</label>
    <input id="q" type="text" name="question" maxlength="500" placeholder="What is the difference between a process and a thread?" required autofocus></div>
    <div><button class="btn" type="submit">Ask</button></div>
  </form>
</section>

{% for h in history %}
<section class="panel">
  <h2>{{ h.question }}</h2>
  <div class="answer"><p>{{ h.answer }}</p></div>
  {% if h.sources %}
  <p class="hint" style="margin-top:1rem">{% if h.used_ai %}Sources from your notes:{% else %}Most relevant passages:{% endif %}</p>
  {% for s in h.sources %}
  <div class="concept"><b>[{{ s.n }}]</b> <a href="{{ url_for('note_detail', note_id=s.note_id) }}">{{ s.title }}</a><br><span class="muted">{{ s.snippet }}...</span></div>
  {% endfor %}
  {% endif %}
</section>
{% else %}<p class="empty">No questions yet.</p>{% endfor %}

{% if history %}
<form method="post" action="{{ url_for('clear_chat') }}" onsubmit="return confirm('Clear all chat history?')"><button class="btn danger" type="submit">Clear history</button></form>
{% endif %}
{% endblock %}
''',
    'attempt.html': r'''{% extends "base.html" %}
{% block title %}Result · Study Assistant{% endblock %}
{% block content %}
<section class="nextup">
  <small>{{ quiz.title }}</small>
  <h1>{{ att.score }} / {{ att.total_questions }} correct</h1>
  <div class="meta">{{ att.percentage|round|int }}%</div>
  <a class="btn" href="{{ url_for('take_quiz', quiz_id=quiz.id) }}">Try again</a>
</section>
{% for r in rows %}
<section class="panel">
  <h2>{{ loop.index }}. {{ r.question_text }}</h2>
  {% for letter, text in (('A', r.option_a), ('B', r.option_b), ('C', r.option_c), ('D', r.option_d)) %}
  <div class="opt {% if letter == r.correct_option %}correct{% elif letter == r.selected_option %}wrong{% endif %}">
    <b>{{ letter }}.</b> <span>{{ text }}</span>
    {% if letter == r.correct_option %}<em> (correct)</em>{% elif letter == r.selected_option %}<em> (your answer)</em>{% endif %}
  </div>
  {% endfor %}
  {% if r.explanation %}<p class="hint">{{ r.explanation }}</p>{% endif %}
</section>
{% endfor %}
{% endblock %}
''',
    'base.html': r'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{% block title %}Study Assistant{% endblock %}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@600;700&family=Source+Sans+3:wght@400;600&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="{{ url_for('css') }}">
</head>
<body>
{% if session.user_id %}
<header class="topbar">
  <a class="brand" href="{{ url_for('dashboard') }}">Study Assistant</a>
  <nav>
    <a href="{{ url_for('dashboard') }}" {% if request.endpoint=='dashboard' %}class="active"{% endif %}>Dashboard</a>
    <a href="{{ url_for('notes') }}" {% if request.endpoint in ('notes','note_detail') %}class="active"{% endif %}>Notes</a>
    <a href="{{ url_for('progress') }}" {% if request.endpoint=='progress' %}class="active"{% endif %}>Progress</a>
    <a href="{{ url_for('planner') }}" {% if request.endpoint=='planner' %}class="active"{% endif %}>Planner</a>
    <a href="{{ url_for('ask_notes') }}" {% if request.endpoint=='ask_notes' %}class="active"{% endif %}>Ask notes</a>
    <a href="{{ url_for('quizzes') }}" {% if request.endpoint in ('quizzes','take_quiz','attempt') %}class="active"{% endif %}>Quizzes</a>
    <a href="{{ url_for('flashcards') }}" {% if request.endpoint in ('flashcards','deck') %}class="active"{% endif %}>Flashcards</a>
    <a href="{{ url_for('upload_note') }}" {% if request.endpoint=='upload_note' %}class="active"{% endif %}>Add notes</a>
  </nav>
  <span class="who">{{ session.username }}</span>
  <a href="{{ url_for('logout') }}">Log out</a>
</header>
{% endif %}
<main>
  {% with msgs = get_flashed_messages(with_categories=true) %}
    {% for cat, m in msgs %}<div class="flash {{ cat }}" role="status">{{ m }}</div>{% endfor %}
  {% endwith %}
  {% block content %}{% endblock %}
</main>
</body>
</html>
''',
    'dashboard.html': r'''{% extends "base.html" %}
{% block title %}Dashboard · Study Assistant{% endblock %}
{% block content %}
{% if tasks %}
{% set t = tasks[0] %}
<section class="nextup">
  <small>Next up · {{ t.subject }}</small>
  <h1>{{ t.title }}</h1>
  <div class="meta">{{ t.estimated_mins }} min{% if t.deadline %} · due {{ t.deadline }}{% if t.deadline < today %} (overdue){% endif %}{% endif %}</div>
  <a class="btn" href="{{ url_for('notes') }}">Open my notes</a>
</section>
{% else %}
<section class="nextup">
  <small>Daily goal: {{ goal }} min</small>
  <h1>Nothing scheduled</h1>
  <div class="meta">Add notes to start building your study plan.</div>
  <a class="btn" href="{{ url_for('upload_note') }}">Add notes</a>
</section>
{% endif %}

<div class="stats">
  <div class="stat"><b>{{ stats.notes }}</b><span>Notes</span></div>
  <div class="stat"><b>{{ stats.decks }}</b><span>Flashcard decks</span></div>
  <div class="stat"><b>{{ stats.quizzes }}</b><span>Quizzes</span></div>
  <div class="stat"><b>{{ stats.due }}</b><span>Cards due today</span></div>
  <div class="stat"><b>{% if stats.avg_score is not none %}{{ stats.avg_score }}%{% else %}–{% endif %}</b><span>Average quiz score</span></div>
</div>

<div class="grid2">
  <section class="panel">
    <h2>Study queue</h2>
    {% for t in tasks %}
    <div class="task">
      <div><b>{{ t.title }}</b><br><span class="muted">{{ t.subject }} · {{ t.estimated_mins }} min</span></div>
      <div style="text-align:right">
        <span class="tag {{ t.priority }}">{{ t.priority }}</span><br>
        {% if t.deadline %}<span class="{% if t.deadline < today %}late{% else %}muted{% endif %}">{{ t.deadline }}</span>{% endif %}
      </div>
    </div>
    {% else %}<p class="empty">No pending tasks.</p>{% endfor %}
  </section>

  <section class="panel">
    <h2>Recent notes</h2>
    {% for n in recent %}
      <div class="task"><a href="{{ url_for('note_detail', note_id=n.id) }}">{{ n.title }}</a><span class="muted">{{ n.created_at[:10] }}</span></div>
    {% else %}<p class="empty">No notes yet. <a href="{{ url_for('upload_note') }}">Add your first note</a>.</p>{% endfor %}
  </section>
</div>
{% endblock %}
''',
    'deck.html': r'''{% extends "base.html" %}
{% block title %}{{ deck.title }} · Study Assistant{% endblock %}
{% block content %}
<h1>{{ deck.title }}</h1>
<p class="muted">{{ due }} of {{ total }} cards due today{% if study_all %} · studying all cards{% endif %}</p>
<p class="muted" id="progress"></p>

<div id="study" {% if not cards %}hidden{% endif %}>
  <button type="button" class="fc" id="card" aria-live="polite">
    <small id="side">Question</small>
    <span id="text"></span>
    <em id="tip">Tap the card to see the answer</em>
  </button>
  <div class="rate" id="rate" hidden>
    <span class="muted">How well did you know it?</span>
    <button class="btn danger" data-r="hard" type="button">Hard</button>
    <button class="btn ghost" data-r="medium" type="button">Medium</button>
    <button class="btn" data-r="easy" type="button">Easy</button>
  </div>
  <p><button class="btn ghost" id="mark" type="button">Bookmark</button></p>
</div>

<section class="panel empty" id="done" hidden>
  <h2>Deck finished</h2>
  <p>Each card is now scheduled by how well you knew it. Hard cards return tomorrow, easy ones later.</p>
  <a class="btn" href="{{ url_for('deck', deck_id=deck.id) }}">Study again</a>
  <a class="btn ghost" href="{{ url_for('flashcards') }}">All decks</a>
</section>
{% if not cards %}
<section class="panel empty">
  {% if total == 0 %}<p>This deck has no cards.</p>
  {% else %}<h2>All caught up</h2>
  <p>{% if next_due %}Next card is due on {{ next_due }}.{% endif %} The app schedules each card using spaced repetition.</p>
  <a class="btn ghost" href="{{ url_for('deck', deck_id=deck.id, all=1) }}">Study all cards anyway</a>{% endif %}
</section>
{% endif %}

<form method="post" action="{{ url_for('delete_deck', deck_id=deck.id) }}" style="margin-top:2rem" onsubmit="return confirm('Delete this deck?')">
  <button class="btn danger" type="submit">Delete deck</button>
</form>

<script>
var cards = {{ cards|tojson }};
var i = 0, showingBack = false;
var $ = function (id) { return document.getElementById(id); };
function post(url, body) {
  return fetch(url, {method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'}, body: body || ''});
}
function render() {
  if (i >= cards.length) { $('study').hidden = true; $('done').hidden = false; $('progress').textContent = ''; return; }
  var c = cards[i];
  showingBack = false;
  $('side').textContent = 'Question';
  $('text').textContent = c.front;
  $('tip').hidden = false;
  $('rate').hidden = true;
  $('mark').textContent = c.marked ? 'Bookmarked' : 'Bookmark';
  $('progress').textContent = 'Card ' + (i + 1) + ' of ' + cards.length;
}
$('card').addEventListener('click', function () {
  if (i >= cards.length) return;
  showingBack = !showingBack;
  var c = cards[i];
  $('side').textContent = showingBack ? 'Answer' : 'Question';
  $('text').textContent = showingBack ? c.back : c.front;
  $('tip').hidden = showingBack;
  $('rate').hidden = !showingBack;
});
document.querySelectorAll('[data-r]').forEach(function (b) {
  b.addEventListener('click', function () {
    post('/card/' + cards[i].id + '/review', 'rating=' + b.getAttribute('data-r'));
    i += 1; render();
  });
});
$('mark').addEventListener('click', function () {
  var c = cards[i]; c.marked = !c.marked;
  post('/card/' + c.id + '/bookmark');
  $('mark').textContent = c.marked ? 'Bookmarked' : 'Bookmark';
});
if (cards.length) render();
</script>
{% endblock %}
''',
    'flashcards.html': r'''{% extends "base.html" %}
{% block title %}Flashcards · Study Assistant{% endblock %}
{% block content %}
<h1>Flashcard decks</h1>
<section class="panel notelist">
  {% for d in decks %}
  <div class="row">
    <div><a class="title" href="{{ url_for('deck', deck_id=d.id) }}">{{ d.title }}</a><br>
      <span class="muted">{{ d.total }} cards · {{ d.due }} due today · {{ d.reviewed }} reviewed</span></div>
    <a class="btn ghost" href="{{ url_for('deck', deck_id=d.id) }}">Study</a>
  </div>
  {% else %}<p class="empty">No decks yet. Open a note and choose Make flashcards.</p>{% endfor %}
</section>
{% endblock %}
''',
    'login.html': r'''{% extends "base.html" %}
{% block title %}Log in · Study Assistant{% endblock %}
{% block content %}
<div class="auth panel">
  <h1>Log in</h1>
  <p class="muted">Pick up where you left off.</p>
  <form method="post" class="stack">
    <div><label for="u">Username or email</label><input id="u" type="text" name="username" required autofocus></div>
    <div><label for="p">Password</label><input id="p" type="password" name="password" required></div>
    <button class="btn" type="submit">Log in</button>
  </form>
  <p class="hint">New here? <a href="{{ url_for('register') }}">Create an account</a></p>
</div>
{% endblock %}
''',
    'note_detail.html': r'''{% extends "base.html" %}
{% block title %}{{ note.title }} · Study Assistant{% endblock %}
{% block content %}
<h1>{{ note.title }}</h1>
<p class="muted">{{ note.original_filename }} · {{ note.word_count }} words · added {{ note.created_at[:10] }}</p>

<section class="panel">
  <h2>Summary</h2>
  {% if summary %}<p>{{ summary.summary_text }}</p>
  <p class="hint">{{ summary.sentence_count }} sentences · {{ (summary.compression_ratio*100)|round|int }}% of original length</p>
  {% else %}<p class="empty">No summary yet.</p>{% endif %}
</section>

<section class="panel">
  <h2>Key concepts</h2>
  {% for c in concepts %}
  <div class="concept"><b>{{ c.term }}</b><br><span class="muted">{{ c.definition }}</span></div>
  {% else %}<p class="empty">No key concepts found.</p>{% endfor %}
</section>

<section class="panel">
  <h2>AI tools</h2>
  <form method="post" action="{{ url_for('set_language') }}" class="inline" style="margin-bottom:1.25rem">
    <label for="lg">AI language</label>
    <select id="lg" name="lang" onchange="this.form.submit()">
      {% for code, name in (('en','English'),('kn','Kannada'),('hi','Hindi')) %}<option value="{{ code }}" {% if session.get('lang','en') == code %}selected{% endif %}>{{ name }}</option>{% endfor %}
    </select>
  </form>
  <form method="post" action="{{ url_for('improve_note', note_id=note.id) }}" style="margin-bottom:1.25rem" onsubmit="var b=this.querySelector('button');b.disabled=true;b.textContent='Improving...'">
    <button class="btn ghost" type="submit">Improve summary and key concepts with AI</button>
  </form>
  <form method="post" action="{{ url_for('generate_quiz', note_id=note.id) }}" class="inline" onsubmit="var b=this.querySelector('button');b.disabled=true;b.textContent='Making quiz...'">
    <label for="d" class="sr">Difficulty</label>
    <select id="d" name="difficulty">{% for lv in ("easy", "medium", "hard") %}<option {% if lv == suggest %}selected{% endif %}>{{ lv }}</option>{% endfor %}</select>
    <button class="btn" type="submit">Make AI quiz</button>
  </form>
  {% if suggest_avg is not none %}<p class="hint">Suggested level: {{ suggest }} (your recent average on this note is {{ suggest_avg }}%).</p>{% endif %}
  <form method="post" action="{{ url_for('generate_flashcards', note_id=note.id) }}" style="margin-top:.75rem" onsubmit="var b=this.querySelector('button');b.disabled=true;b.textContent='Making cards...'">
    <button class="btn" type="submit">Make flashcards</button>
  </form>
  <form method="post" action="{{ url_for('ask_note', note_id=note.id) }}" class="stack" style="margin-top:1.25rem" onsubmit="var b=this.querySelector('button');b.disabled=true;b.textContent='Thinking...'">
    <div><label for="qn">Ask a doubt about this note</label>
    <input id="qn" type="text" name="question" value="{{ question or '' }}" placeholder="Explain paging in simple words" required></div>
    <div><button class="btn ghost" type="submit">Ask AI</button></div>
  </form>
  {% if answer %}<div class="answer"><b>Answer</b><p>{{ answer }}</p></div>{% endif %}
</section>

<section class="panel">
  <h2>Original text</h2>
  <pre class="raw">{{ note.raw_text }}</pre>
</section>

<form method="post" action="{{ url_for('delete_note', note_id=note.id) }}" onsubmit="return confirm('Delete this note and its summary, concepts, quizzes and flashcards?')">
  <button class="btn danger" type="submit">Delete note</button>
</form>
{% endblock %}
''',
    'notes.html': r'''{% extends "base.html" %}
{% block title %}Notes · Study Assistant{% endblock %}
{% block content %}
<div style="display:flex;justify-content:space-between;align-items:center;gap:1rem;flex-wrap:wrap">
  <h1>Your notes</h1><a class="btn" href="{{ url_for('upload_note') }}">Add notes</a>
</div>
<section class="panel notelist" style="margin-top:1rem">
  {% for n in notes %}
  <div class="row">
    <div><a class="title" href="{{ url_for('note_detail', note_id=n.id) }}">{{ n.title }}</a><br>
      <span class="muted">{{ n.original_filename }} · {{ n.word_count }} words · {{ n.created_at[:10] }}</span></div>
    <a class="btn ghost" href="{{ url_for('note_detail', note_id=n.id) }}">Open</a>
  </div>
  {% else %}<p class="empty">No notes yet. Upload a .txt or .pdf, or paste your text.</p>{% endfor %}
</section>
{% endblock %}
''',
    'planner.html': r'''{% extends "base.html" %}
{% block title %}Planner · Study Assistant{% endblock %}
{% block content %}
<h1>Study planner</h1>

<section class="panel">
  <h2>Today: {{ used }} of {{ goal }} min planned</h2>
  <div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="{{ goal }}" aria-valuenow="{{ used }}"><span style="width: {{ (100 * used / goal)|round|int if goal else 0 }}%"></span></div>
  {% for t in today_tasks %}
  <div class="task">
    <div><b>{{ t.title }}</b><br><span class="muted">{{ t.subject }} · study {{ t.allocated }} of {{ t.estimated_mins }} min</span><br>
      {% if t.deadline %}<span class="{% if t.days_left < 0 %}late{% else %}muted{% endif %}">
        {% if t.days_left < 0 %}Overdue by {{ -t.days_left }} day{{ '' if t.days_left == -1 else 's' }}
        {% elif t.days_left == 0 %}Due today{% else %}Due in {{ t.days_left }} day{{ '' if t.days_left == 1 else 's' }}{% endif %}
        ({{ t.deadline }})</span>{% endif %}</div>
    <div class="acts"><span class="tag {{ t.priority }}">{{ t.priority }}</span>
      <form method="post" action="{{ url_for('toggle_task', task_id=t.id) }}"><button class="btn" type="submit">Done</button></form>
      <form method="post" action="{{ url_for('delete_task', task_id=t.id) }}" onsubmit="return confirm('Delete this task?')"><button class="btn danger" type="submit">Delete</button></form></div>
  </div>
  {% else %}<p class="empty">Nothing planned. Add a task below.</p>{% endfor %}
  <form method="post" action="{{ url_for('set_goal') }}" class="inline" style="margin-top:1rem">
    <label for="g">Daily goal (minutes)</label>
    <input id="g" type="number" name="goal" min="15" max="720" value="{{ goal }}" style="width:110px">
    <button class="btn ghost" type="submit">Save goal</button>
  </form>
</section>

<section class="panel">
  <h2>Add a task</h2>
  <form method="post" action="{{ url_for('add_task') }}" class="stack">
    <div><label for="ti">What do you need to study?</label><input id="ti" type="text" name="title" required></div>
    <div class="grid2">
      <div><label for="su">Subject</label><input id="su" type="text" name="subject" placeholder="Operating Systems"></div>
      <div><label for="mi">Minutes needed</label><input id="mi" type="number" name="minutes" min="5" max="480" value="45"></div>
      <div><label for="pr">Priority</label><select id="pr" name="priority"><option value="high">high</option><option value="medium" selected>medium</option><option value="low">low</option></select></div>
      <div><label for="dl">Deadline</label><input id="dl" type="date" name="deadline" min="{{ today }}"></div>
    </div>
    <div><button class="btn" type="submit">Add task</button></div>
  </form>
</section>

{% if later_tasks %}
<section class="panel">
  <h2>Later (does not fit today's goal)</h2>
  {% for t in later_tasks %}
  <div class="task">
    <div><b>{{ t.title }}</b><br><span class="muted">{{ t.subject }} · {{ t.estimated_mins }} min{% if t.deadline %} · due {{ t.deadline }}{% endif %}</span></div>
    <div class="acts"><span class="tag {{ t.priority }}">{{ t.priority }}</span>
      <form method="post" action="{{ url_for('toggle_task', task_id=t.id) }}"><button class="btn ghost" type="submit">Done</button></form>
      <form method="post" action="{{ url_for('delete_task', task_id=t.id) }}" onsubmit="return confirm('Delete this task?')"><button class="btn danger" type="submit">Delete</button></form></div>
  </div>
  {% endfor %}
</section>
{% endif %}

{% if done %}
<section class="panel">
  <h2>Recently completed</h2>
  {% for t in done %}
  <div class="task"><div><s>{{ t.title }}</s><br><span class="muted">{{ t.subject }}</span></div>
    <form method="post" action="{{ url_for('toggle_task', task_id=t.id) }}"><button class="btn ghost" type="submit">Undo</button></form></div>
  {% endfor %}
</section>
{% endif %}

<p class="hint">Order is based on priority and deadline: tasks that are high priority and due soon (or overdue) come first.</p>
{% endblock %}
''',
    'progress.html': r'''{% extends "base.html" %}
{% block title %}Progress · Study Assistant{% endblock %}
{% block content %}
<h1>Your progress</h1>

<div class="stats">
  <div class="stat"><b>{{ attempts|length }}</b><span>Recent quiz attempts</span></div>
  <div class="stat"><b>{% if avg is not none %}{{ avg }}%{% else %}–{% endif %}</b><span>Average score</span></div>
  <div class="stat"><b>{{ due }}</b><span>Flashcards due today</span></div>
</div>

<section class="panel">
  <h2>Topic strength</h2>
  {% for t in topics %}
  <div class="topic">
    <div class="topic-head"><b>{{ t.topic }}</b>
      <span class="muted">{{ t.correct }} of {{ t.answered }} correct · {{ t.accuracy }}%</span>
      {% if t.weak %}<span class="tag high">needs work</span>{% endif %}</div>
    <div class="bar {% if t.weak %}weak{% endif %}" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="{{ t.accuracy }}"><span style="width: {{ t.accuracy }}%"></span></div>
  </div>
  {% else %}<p class="empty">Take a quiz to see which topics are strong and which need work.</p>{% endfor %}
</section>

{% if attempts %}
<section class="panel">
  <h2>Recent quiz scores</h2>
  <div class="trend">
    {% for a in attempts %}
    <div class="col" title="{{ a.title }}: {{ a.percentage|round|int }}%"><span class="val">{{ a.percentage|round|int }}%</span><div class="fill" style="height: {{ a.percentage|round|int }}%"></div></div>
    {% endfor %}
  </div>
  <p class="hint">Oldest on the left, latest on the right.</p>
</section>
{% endif %}

<section class="panel">
  <h2>Build my study plan</h2>
  <p class="muted">Adds planner tasks for your weakest quiz topics{% if weak %} ({{ weak|map(attribute='topic')|join(', ') }}){% endif %}{% if due %} and your {{ due }} due flashcards{% endif %}. Nothing is added twice.</p>
  <form method="post" action="{{ url_for('build_plan') }}"><button class="btn" type="submit">Build my study plan</button></form>
</section>
{% endblock %}
''',
    'quiz_take.html': r'''{% extends "base.html" %}
{% block title %}{{ quiz.title }} · Study Assistant{% endblock %}
{% block content %}
<h1>{{ quiz.title }}</h1>
<p class="muted">{{ questions|length }} questions · {{ quiz.difficulty }}</p>
<form method="post" action="{{ url_for('submit_quiz', quiz_id=quiz.id) }}">
  {% for q in questions %}
  <section class="panel">
    <h2>{{ loop.index }}. {{ q.question_text }}</h2>
    {% for letter, text in (('A', q.option_a), ('B', q.option_b), ('C', q.option_c), ('D', q.option_d)) %}
    <label class="opt"><input type="radio" name="q{{ q.id }}" value="{{ letter }}"> <span>{{ text }}</span></label>
    {% endfor %}
  </section>
  {% else %}<p class="empty">This quiz has no questions.</p>{% endfor %}
  {% if questions %}<button class="btn" type="submit">Submit answers</button>{% endif %}
</form>
{% endblock %}
''',
    'quizzes.html': r'''{% extends "base.html" %}
{% block title %}Quizzes · Study Assistant{% endblock %}
{% block content %}
<h1>Your quizzes</h1>
<section class="panel notelist">
  {% for q in quizzes %}
  <div class="row">
    <div><a class="title" href="{{ url_for('take_quiz', quiz_id=q.id) }}">{{ q.title }}</a><br>
      <span class="muted">{{ q.total_questions }} questions · {{ q.difficulty }}{% if q.best is not none %} · best {{ q.best|round|int }}%{% endif %}</span></div>
    <div class="acts"><a class="btn ghost" href="{{ url_for('take_quiz', quiz_id=q.id) }}">Start</a>
      <form method="post" action="{{ url_for('delete_quiz', quiz_id=q.id) }}" onsubmit="return confirm('Delete this quiz and its scores?')"><button class="btn danger" type="submit">Delete</button></form></div>
  </div>
  {% else %}<p class="empty">No quizzes yet. Open a note and choose Make AI quiz.</p>{% endfor %}
</section>
{% if quizzes %}
<form method="post" action="{{ url_for('clear_quizzes') }}" onsubmit="return confirm('Delete ALL quizzes and scores?')">
  <button class="btn danger" type="submit">Delete all quizzes</button>
</form>
{% endif %}
{% endblock %}
''',
    'register.html': r'''{% extends "base.html" %}
{% block title %}Create account · Study Assistant{% endblock %}
{% block content %}
<div class="auth panel">
  <h1>Create account</h1>
  <form method="post" class="stack">
    <div><label for="u">Username</label><input id="u" type="text" name="username" required autofocus></div>
    <div><label for="e">Email</label><input id="e" type="email" name="email" required></div>
    <div><label for="p">Password</label><input id="p" type="password" name="password" minlength="6" required>
      <p class="hint">At least 6 characters.</p></div>
    <button class="btn" type="submit">Create account</button>
  </form>
  <p class="hint">Already have an account? <a href="{{ url_for('login') }}">Log in</a></p>
</div>
{% endblock %}
''',
    'upload.html': r'''{% extends "base.html" %}
{% block title %}Add notes · Study Assistant{% endblock %}
{% block content %}
<h1>Add notes</h1>
<form method="post" action="{{ url_for('set_language') }}" class="inline" style="margin-bottom:1rem">
  <label for="lg">AI language for summary and quizzes</label>
  <select id="lg" name="lang" onchange="this.form.submit()">
    {% for code, name in (('en','English'),('kn','Kannada'),('hi','Hindi')) %}<option value="{{ code }}" {% if session.get('lang','en') == code %}selected{% endif %}>{{ name }}</option>{% endfor %}
  </select>
</form>
<section class="panel">
  <form method="post" enctype="multipart/form-data" class="stack">
    <div><label for="t">Title (optional)</label><input id="t" type="text" name="title"></div>
    <div><label for="f">Upload a file</label><input id="f" type="file" name="file" accept=".txt,.pdf">
      <p class="hint">.txt or .pdf, up to 10 MB. Scanned PDFs without text won't work.</p></div>
    <div><label for="p">Or paste your notes</label><textarea id="p" name="pasted_text"></textarea></div>
    <div><button class="btn" type="submit">Save and summarize</button></div>
  </form>
</section>
{% endblock %}
''',
}

app = Flask(__name__)
app.jinja_loader = DictLoader(TEMPLATES)


@app.route("/style.css")
def css():
    return Response(CSS, mimetype="text/css")


def init_db():
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)
    con.commit()
    con.close()
# Change this before deploying. Set SECRET_KEY as an environment variable.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-change-me")
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB


# ---------- database ----------
_migrated = set()


def ensure_columns(db):
    """Add spaced-repetition columns to older databases (safe to run many times)."""
    db.execute("""CREATE TABLE IF NOT EXISTS chat_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, question TEXT NOT NULL,
        answer TEXT NOT NULL, sources TEXT DEFAULT '[]', used_ai INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE)""")
    cols = {r[1] for r in db.execute("PRAGMA table_info(flashcards)")}
    if cols:
        for name, ddl in (("ease_factor", "REAL DEFAULT 2.5"), ("interval_days", "INTEGER DEFAULT 0"),
                          ("repetitions", "INTEGER DEFAULT 0"), ("next_review", "TEXT")):
            if name not in cols:
                db.execute(f"ALTER TABLE flashcards ADD COLUMN {name} {ddl}")
        db.commit()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        if DB_PATH not in _migrated:
            ensure_columns(g.db)
            _migrated.add(DB_PATH)
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


# ---------- simple text helpers (placeholder for real NLP) ----------
STOPWORDS = set("""a an the and or but if of to in on at by for with from as is are was were be been
being it its this that these those which who whom what when where how not no do does did can could
should would will may might must than then so such also into about over under between each other
their there they them we you your i he she his her our us""".split())


def split_sentences(text):
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [p.strip() for p in parts if len(p.strip()) > 20]


def tokenize(text):
    return [w for w in re.findall(r"[A-Za-z][A-Za-z\-]+", text.lower())
            if w not in STOPWORDS and len(w) > 2]


def summarize(text, n=3):
    """Frequency-based extractive summary. Swap this for TextRank / a
    transformer model later."""
    sentences = split_sentences(text)
    if len(sentences) <= n:
        return sentences
    freq = Counter(tokenize(text))
    scored = []
    for i, s in enumerate(sentences):
        words = tokenize(s)
        score = sum(freq[w] for w in words) / (len(words) or 1)
        scored.append((score, i, s))
    top = sorted(scored, reverse=True)[:n]
    return [s for _, _, s in sorted(top, key=lambda t: t[1])]


def key_concepts(text, n=6):
    """Top frequent words with the sentence that best defines them."""
    sentences = split_sentences(text)
    freq = Counter(tokenize(text))
    out = []
    for term, count in freq.most_common(n):
        definition = next((s for s in sentences if term in s.lower()), "")
        out.append((term.title(), definition, float(count)))
    return out


def clean_text(text):
    """Remove broken symbols (like the box character from PDF bullets)."""
    out = []
    text = text.replace("\u00a0", " ")
    for ch in text:
        cat = unicodedata.category(ch)
        if ch in "\n\t" or not (cat.startswith("C") or cat == "So"):
            out.append(ch)
    return re.sub(r"[ \t]+", " ", "".join(out))


def extract_text(path, ext):
    return clean_text(_extract_raw(path, ext))


def _extract_raw(path, ext):
    if ext == "txt":
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    from pypdf import PdfReader
    reader = PdfReader(path)
    return "\n".join((p.extract_text() or "") for p in reader.pages)


# ---------- auth ----------
@app.route("/")
def index():
    return redirect(url_for("dashboard" if "user_id" in session else "login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form["username"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        if not username or not email or len(password) < 6:
            flash("Fill all fields. Password needs at least 6 characters.", "error")
            return render_template("register.html")
        db = get_db()
        try:
            cur = db.execute(
                "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                (username, email, generate_password_hash(password)))
            db.execute("INSERT INTO user_preferences (user_id) VALUES (?)",
                       (cur.lastrowid,))
            db.commit()
        except sqlite3.IntegrityError:
            flash("That username or email is already registered.", "error")
            return render_template("register.html")
        flash("Account created. Log in to continue.", "ok")
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        ident = request.form["username"].strip()
        user = get_db().execute(
            "SELECT * FROM users WHERE username = ? OR email = ?",
            (ident, ident.lower())).fetchone()
        if user and check_password_hash(user["password_hash"], request.form["password"]):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect(url_for("dashboard"))
        flash("Wrong username or password.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------- dashboard ----------
@app.route("/dashboard")
@login_required
def dashboard():
    db, uid = get_db(), session["user_id"]
    refresh_plan(db, uid)
    one = lambda sql: db.execute(sql, (uid,)).fetchone()[0]
    stats = {
        "notes": one("SELECT COUNT(*) FROM notes WHERE user_id=?"),
        "quizzes": one("SELECT COUNT(*) FROM quizzes WHERE user_id=?"),
        "decks": one("SELECT COUNT(*) FROM flashcard_decks WHERE user_id=?"),
        "attempts": one("SELECT COUNT(*) FROM quiz_attempts WHERE user_id=?"),
    }
    avg = db.execute("SELECT AVG(percentage) FROM quiz_attempts WHERE user_id=?",
                     (uid,)).fetchone()[0]
    stats["avg_score"] = round(avg) if avg is not None else None
    stats["due"] = due_card_count(db, uid)
    tasks = db.execute(
        """SELECT * FROM study_tasks WHERE user_id=? AND is_completed=0
           ORDER BY scheduling_score DESC, deadline LIMIT 5""", (uid,)).fetchall()
    goal = one("SELECT daily_goal_mins FROM users WHERE id=?")
    recent = db.execute(
        "SELECT id, title, created_at FROM notes WHERE user_id=? ORDER BY id DESC LIMIT 3",
        (uid,)).fetchall()
    return render_template("dashboard.html", stats=stats, tasks=tasks, goal=goal,
                           recent=recent, today=date.today().isoformat())


# ---------- notes ----------
@app.route("/notes")
@login_required
def notes():
    rows = get_db().execute(
        "SELECT id, title, original_filename, file_type, word_count, created_at "
        "FROM notes WHERE user_id=? ORDER BY id DESC", (session["user_id"],)).fetchall()
    return render_template("notes.html", notes=rows)


@app.route("/notes/upload", methods=["GET", "POST"])
@login_required
def upload_note():
    if request.method == "POST":
        file = request.files.get("file")
        pasted = request.form.get("pasted_text", "").strip()
        title = request.form.get("title", "").strip()
        text, filename, ext, saved_path = "", "", "txt", None

        if file and file.filename:
            filename = secure_filename(file.filename)
            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            if ext not in ALLOWED:
                flash("Only .txt and .pdf files are supported.", "error")
                return render_template("upload.html")
            os.makedirs(UPLOAD_DIR, exist_ok=True)
            saved_path = os.path.join(UPLOAD_DIR, f"{session['user_id']}_{filename}")
            file.save(saved_path)
            text = extract_text(saved_path, ext)
        elif pasted:
            text, filename = clean_text(pasted), "pasted_text.txt"
        if len(text.strip()) < 50:
            flash("Could not find enough text. Upload a file or paste your notes.", "error")
            return render_template("upload.html")

        title = title or filename.rsplit(".", 1)[0].replace("_", " ")
        db, uid = get_db(), session["user_id"]
        cur = db.execute(
            """INSERT INTO notes (user_id, title, original_filename, file_type,
               file_path, word_count, raw_text) VALUES (?,?,?,?,?,?,?)""",
            (uid, title, filename, ext, saved_path, len(text.split()), text))
        note_id = cur.lastrowid

        try:
            summary_text, concepts = ai_analyze(text)
            msg = "Note saved with an AI summary and key concepts."
        except AIError as e:
            summary_text = " ".join(summarize(text))
            concepts = [(t, d) for t, d, _ in key_concepts(text)]
            msg = f"Note saved with a basic summary. AI was not used: {e}"
        save_analysis(db, uid, note_id, text, summary_text, concepts)
        db.commit()
        flash(msg, "ok")
        return redirect(url_for("note_detail", note_id=note_id))
    return render_template("upload.html")


def suggested_difficulty(avg):
    """Adaptive quiz: raise the level when scores are high, lower it when they are low."""
    if avg is None:
        return "medium", None
    avg = round(avg)
    return ("hard" if avg >= 80 else "easy" if avg < 50 else "medium"), avg


@app.route("/notes/<int:note_id>")
@login_required
def note_detail(note_id, question=None, answer=None):
    db, uid = get_db(), session["user_id"]
    note = db.execute("SELECT * FROM notes WHERE id=? AND user_id=?",
                      (note_id, uid)).fetchone()
    if not note:
        return render_template("404.html"), 404
    summary = db.execute("SELECT * FROM summaries WHERE note_id=? ORDER BY id DESC",
                         (note_id,)).fetchone()
    concepts = db.execute(
        "SELECT * FROM key_concepts WHERE note_id=? ORDER BY importance_score DESC",
        (note_id,)).fetchall()
    recent = db.execute(
        """SELECT AVG(percentage) FROM (SELECT a.percentage FROM quiz_attempts a
           JOIN quizzes q ON q.id = a.quiz_id WHERE a.user_id=? AND q.note_id=?
           ORDER BY a.id DESC LIMIT 3)""", (uid, note_id)).fetchone()[0]
    suggest, suggest_avg = suggested_difficulty(recent)
    return render_template("note_detail.html", note=note, summary=summary,
                           concepts=concepts, question=question, answer=answer,
                           suggest=suggest, suggest_avg=suggest_avg)


@app.route("/notes/<int:note_id>/delete", methods=["POST"])
@login_required
def delete_note(note_id):
    db, uid = get_db(), session["user_id"]
    db.execute("DELETE FROM quizzes WHERE note_id=? AND user_id=?", (note_id, uid))
    db.execute("DELETE FROM flashcard_decks WHERE note_id=? AND user_id=?", (note_id, uid))
    db.execute("DELETE FROM notes WHERE id=? AND user_id=?", (note_id, uid))
    db.commit()
    flash("Note deleted with its quizzes and flashcards.", "ok")
    return redirect(url_for("notes"))



# ---------- Gemini AI ----------
class AIError(Exception):
    pass


GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
_model_cache = {}


def get_api_key():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        path = os.path.join(BASE_DIR, "gemini_key.txt")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                key = f.read().strip()
    return key


def _http_json(url, key, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url, data=data, method="POST" if body is not None else "GET",
        headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error", {}).get("message", "")
        except Exception:
            msg = ""
        print(f"[AI] HTTP {e.code}: {msg[:300]}")
        if e.code in (400, 403) and "API key" in msg:
            raise AIError("Your API key was rejected. Check gemini_key.txt.")
        err = AIError(
            "Free limit reached for the AI models. Wait a few minutes and try again."
            if e.code == 429 else f"AI error {e.code}: {msg[:150]}")
        err.retry_next = e.code in (429, 404, 500, 503)
        raise err
    except urllib.error.URLError:
        raise AIError("Could not reach the AI service. Check your internet.")


def list_models(key):
    """Gemini 'flash' models that can generate text, best candidates first."""
    forced = os.environ.get("GEMINI_MODEL", "").strip()
    if forced:
        return [forced]
    if "list" in _model_cache:
        return _model_cache["list"]
    names = []
    try:
        data = _http_json(f"{GEMINI_BASE}/models?pageSize=200", key)
        bad = ("image", "tts", "live", "audio", "embedding", "robotics",
               "computer", "translate", "learnlm", "gemma", "thinking")
        found = []
        for m in data.get("models", []):
            n = m.get("name", "").replace("models/", "")
            if ("generateContent" in m.get("supportedGenerationMethods", [])
                    and "flash" in n and not any(b in n for b in bad)):
                found.append(n)
        stable = sorted([n for n in found if "preview" not in n and "exp" not in n], reverse=True)
        other = sorted([n for n in found if n not in stable], reverse=True)
        names = stable + other
    except AIError:
        raise
    except Exception:
        pass
    for fallback in ("gemini-2.5-flash", "gemini-2.0-flash"):
        if fallback not in names:
            names.append(fallback)
    _model_cache["list"] = names
    return names


LANGS = {"en": "English", "kn": "Kannada", "hi": "Hindi"}


def lang_clause():
    code = session.get("lang", "en")
    if code not in LANGS or code == "en":
        return ""
    return (f"\n\nIMPORTANT: Write all human-readable text (summary, questions, options, answers, "
            f"explanations, definitions, topics) in {LANGS[code]} using its own script. Keep JSON keys "
            "and the correct-answer letter (A, B, C or D) exactly as specified, in English.")


def gemini(prompt, json_mode=False):
    key = get_api_key()
    if not key:
        raise AIError("No API key found. Put your key in gemini_key.txt next to app.py.")
    body = {"contents": [{"parts": [{"text": prompt + lang_clause()}]}]}
    if json_mode:
        body["generationConfig"] = {"responseMimeType": "application/json"}
    last_err = None
    # If one model is out of free quota or missing, try the next one.
    for model in list_models(key)[:6]:
        try:
            data = _http_json(f"{GEMINI_BASE}/models/{model}:generateContent", key, body)
        except AIError as e:
            last_err = e
            if e.args and getattr(e, "retry_next", False):
                continue
            raise
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        except (KeyError, IndexError):
            last_err = AIError(f"{model} returned no answer.")
            continue
        if text:
            print(f"[AI] answered by {model}")
            return text
    raise last_err or AIError("The AI returned no answer. Try again.")


def ai_text(text, limit=60000):
    """Send the AI as much of the note as possible. For very long notes, take evenly spaced
    pieces from the whole note instead of only the beginning."""
    if len(text) <= limit:
        return text
    parts, size = 6, limit // 6
    starts = [round(i * (len(text) - size) / (parts - 1)) for i in range(parts)]
    return "\n...\n".join(text[a:a + size] for a in starts)


def ai_analyze(text):
    """One AI call: clear summary + key concepts with definitions."""
    prompt = (
        "You help a college student study. Read the notes below. Write a clear summary in 4 to 6 "
        "plain-English sentences. Then list 6 to 8 key concepts, each with a one-sentence "
        "definition taken from or consistent with the notes. Ignore page headers, names of "
        "authors and formatting noise. Return ONLY JSON like "
        '{"summary": "...", "concepts": [{"term": "...", "definition": "..."}]}.\n\nNOTES:\n'
        + ai_text(text))
    raw = gemini(prompt, json_mode=True)
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    try:
        data = json.loads(raw)
        summary = str(data["summary"]).strip()
        concepts = [(str(c["term"]).strip(), str(c.get("definition", "")).strip())
                    for c in data["concepts"] if c.get("term")]
    except (ValueError, KeyError, TypeError):
        raise AIError("The AI answer was not readable. Please try again.")
    if not summary or not concepts:
        raise AIError("The AI returned an empty summary. Please try again.")
    return summary, concepts


def save_analysis(db, uid, note_id, text, summary_text, concepts):
    """Replace this note's summary and key concepts."""
    db.execute("DELETE FROM summaries WHERE note_id=?", (note_id,))
    db.execute("DELETE FROM key_concepts WHERE note_id=?", (note_id,))
    sentences = max(len(re.findall(r"[.!?](?:\s|$)", summary_text)), 1)
    db.execute(
        """INSERT INTO summaries (note_id, user_id, summary_text, sentence_count,
           compression_ratio) VALUES (?,?,?,?,?)""",
        (note_id, uid, summary_text, sentences,
         round(len(summary_text) / max(len(text), 1), 2)))
    for i, (term, definition) in enumerate(concepts):
        db.execute(
            """INSERT INTO key_concepts (note_id, user_id, term, definition,
               importance_score) VALUES (?,?,?,?,?)""",
            (note_id, uid, term, definition, float(len(concepts) - i)))


def generate_quiz_items(text, difficulty, n=5):
    prompt = (
        f"You are a teacher. Create {n} multiple-choice questions ({difficulty} difficulty) "
        "using ONLY the study notes below. Each question has exactly 4 options with one correct "
        "answer. The wrong options must be believable, not silly. Return ONLY a JSON array. "
        'Each item: {"question": str, "options": [4 strings, no letters like A) ], '
        '"correct": "A" or "B" or "C" or "D", "explanation": str, "topic": str}.\n\n'
        "NOTES:\n" + ai_text(text))
    raw = gemini(prompt, json_mode=True)
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    try:
        items = json.loads(raw)
    except ValueError:
        raise AIError("The AI answer was not readable. Please try again.")
    if isinstance(items, dict):
        items = items.get("questions", [])
    good = []
    for it in items:
        opts = it.get("options", [])
        correct = str(it.get("correct", "")).strip().upper()[:1]
        if len(opts) == 4 and correct in "ABCD" and it.get("question"):
            good.append((str(it["question"]), [str(o) for o in opts], correct,
                         str(it.get("explanation", "")), str(it.get("topic", "General"))))
    if not good:
        raise AIError("Could not build a quiz from this note. Try again.")
    return good


@app.route("/language", methods=["POST"])
@login_required
def set_language():
    code = request.form.get("lang", "en")
    session["lang"] = code if code in LANGS else "en"
    back = urlparse(request.referrer or "").path
    if not back.startswith("/") or back.startswith("//"):
        back = url_for("dashboard")
    return redirect(back)


@app.route("/notes/<int:note_id>/improve", methods=["POST"])
@login_required
def improve_note(note_id):
    db, uid = get_db(), session["user_id"]
    note = db.execute("SELECT * FROM notes WHERE id=? AND user_id=?", (note_id, uid)).fetchone()
    if not note:
        return render_template("404.html"), 404
    text = clean_text(note["raw_text"])
    try:
        summary_text, concepts = ai_analyze(text)
    except AIError as e:
        flash(str(e), "error")
        return redirect(url_for("note_detail", note_id=note_id))
    save_analysis(db, uid, note_id, text, summary_text, concepts)
    db.commit()
    flash("Summary and key concepts updated with AI.", "ok")
    return redirect(url_for("note_detail", note_id=note_id))


# ---------- AI: quiz ----------
@app.route("/notes/<int:note_id>/quiz/generate", methods=["POST"])
@login_required
def generate_quiz(note_id):
    db, uid = get_db(), session["user_id"]
    note = db.execute("SELECT * FROM notes WHERE id=? AND user_id=?", (note_id, uid)).fetchone()
    if not note:
        return render_template("404.html"), 404
    difficulty = request.form.get("difficulty", "medium")
    if difficulty not in ("easy", "medium", "hard"):
        difficulty = "medium"
    try:
        items = generate_quiz_items(note["raw_text"], difficulty)
    except AIError as e:
        flash(str(e), "error")
        return redirect(url_for("note_detail", note_id=note_id))
    cur = db.execute(
        "INSERT INTO quizzes (user_id, note_id, title, difficulty, total_questions) VALUES (?,?,?,?,?)",
        (uid, note_id, f"{note['title']} quiz", difficulty, len(items)))
    qid = cur.lastrowid
    for q, o, c, ex, topic in items:
        db.execute(
            """INSERT INTO quiz_questions (quiz_id, question_text, option_a, option_b, option_c,
               option_d, correct_option, explanation, topic) VALUES (?,?,?,?,?,?,?,?,?)""",
            (qid, q, o[0], o[1], o[2], o[3], c, ex, topic))
    db.commit()
    return redirect(url_for("take_quiz", quiz_id=qid))


@app.route("/quizzes")
@login_required
def quizzes():
    rows = get_db().execute(
        """SELECT q.*, (SELECT MAX(percentage) FROM quiz_attempts a WHERE a.quiz_id=q.id) AS best
           FROM quizzes q WHERE q.user_id=? ORDER BY q.id DESC""", (session["user_id"],)).fetchall()
    return render_template("quizzes.html", quizzes=rows)


def _own_quiz(quiz_id):
    return get_db().execute("SELECT * FROM quizzes WHERE id=? AND user_id=?",
                            (quiz_id, session["user_id"])).fetchone()


@app.route("/quiz/<int:quiz_id>/delete", methods=["POST"])
@login_required
def delete_quiz(quiz_id):
    db = get_db()
    db.execute("DELETE FROM quizzes WHERE id=? AND user_id=?", (quiz_id, session["user_id"]))
    db.commit()
    flash("Quiz deleted with its scores.", "ok")
    return redirect(url_for("quizzes"))


@app.route("/quizzes/clear", methods=["POST"])
@login_required
def clear_quizzes():
    db = get_db()
    db.execute("DELETE FROM quizzes WHERE user_id=?", (session["user_id"],))
    db.commit()
    flash("All quizzes and scores deleted.", "ok")
    return redirect(url_for("quizzes"))


@app.route("/quiz/<int:quiz_id>")
@login_required
def take_quiz(quiz_id):
    quiz = _own_quiz(quiz_id)
    if not quiz:
        return render_template("404.html"), 404
    qs = get_db().execute("SELECT * FROM quiz_questions WHERE quiz_id=? ORDER BY id", (quiz_id,)).fetchall()
    return render_template("quiz_take.html", quiz=quiz, questions=qs)


@app.route("/quiz/<int:quiz_id>/submit", methods=["POST"])
@login_required
def submit_quiz(quiz_id):
    quiz = _own_quiz(quiz_id)
    if not quiz:
        return render_template("404.html"), 404
    db, uid = get_db(), session["user_id"]
    qs = db.execute("SELECT * FROM quiz_questions WHERE quiz_id=? ORDER BY id", (quiz_id,)).fetchall()
    score, rows = 0, []
    for q in qs:
        picked = request.form.get(f"q{q['id']}", "").upper()[:1]
        ok = int(picked == q["correct_option"].upper())
        score += ok
        rows.append((q["id"], picked or "-", ok))
    total = len(qs)
    cur = db.execute(
        """INSERT INTO quiz_attempts (quiz_id, user_id, score, total_questions, percentage)
           VALUES (?,?,?,?,?)""", (quiz_id, uid, score, total, round(100 * score / max(total, 1), 1)))
    for qid, picked, ok in rows:
        db.execute("""INSERT INTO quiz_attempt_answers (attempt_id, question_id, selected_option, is_correct)
                      VALUES (?,?,?,?)""", (cur.lastrowid, qid, picked, ok))
    db.commit()
    return redirect(url_for("attempt", attempt_id=cur.lastrowid))


@app.route("/attempt/<int:attempt_id>")
@login_required
def attempt(attempt_id):
    db = get_db()
    att = db.execute("SELECT * FROM quiz_attempts WHERE id=? AND user_id=?",
                     (attempt_id, session["user_id"])).fetchone()
    if not att:
        return render_template("404.html"), 404
    quiz = db.execute("SELECT * FROM quizzes WHERE id=?", (att["quiz_id"],)).fetchone()
    rows = db.execute(
        """SELECT q.*, a.selected_option, a.is_correct FROM quiz_attempt_answers a
           JOIN quiz_questions q ON q.id = a.question_id WHERE a.attempt_id=? ORDER BY q.id""",
        (attempt_id,)).fetchall()
    return render_template("attempt.html", att=att, quiz=quiz, rows=rows)


# ---------- study planner ----------
PRIORITY_W = {"high": 3, "medium": 2, "low": 1}


def days_left(deadline):
    try:
        return (date.fromisoformat(deadline) - date.today()).days
    except (TypeError, ValueError):
        return None


def task_score(priority, deadline):
    """Higher score = study sooner. Priority counts most, then how close the deadline is.
    score = 4 x priority (1-3) + urgency, where urgency grows as the deadline gets close
    and keeps growing (up to 7 days) once a task is overdue."""
    d = days_left(deadline)
    urgency = 0 if d is None else max(0, min(15 - d, 22))
    return float(PRIORITY_W.get(priority, 2) * 4 + urgency)


def refresh_plan(db, uid):
    """Recalculate scores and split the daily goal between pending tasks."""
    goal = db.execute("SELECT daily_goal_mins FROM users WHERE id=?", (uid,)).fetchone()[0]
    rows = db.execute("SELECT * FROM study_tasks WHERE user_id=? AND is_completed=0", (uid,)).fetchall()
    tasks = []
    for r in rows:
        t = dict(r)
        t["score"] = task_score(r["priority"], r["deadline"])
        t["days_left"] = days_left(r["deadline"])
        tasks.append(t)
    tasks.sort(key=lambda t: (-t["score"], t["deadline"] or "9999", t["id"]))
    left = goal
    for t in tasks:
        t["allocated"] = max(0, min(t["estimated_mins"], left))
        left -= t["allocated"]
        db.execute("UPDATE study_tasks SET scheduling_score=?, allocated_slot_mins=? WHERE id=?",
                   (t["score"], t["allocated"], t["id"]))
    db.commit()
    return tasks, goal, goal - left


@app.route("/planner")
@login_required
def planner():
    db, uid = get_db(), session["user_id"]
    tasks, goal, used = refresh_plan(db, uid)
    done = db.execute(
        "SELECT * FROM study_tasks WHERE user_id=? AND is_completed=1 ORDER BY completed_at DESC LIMIT 5",
        (uid,)).fetchall()
    return render_template("planner.html", today_tasks=[t for t in tasks if t["allocated"] > 0],
                           later_tasks=[t for t in tasks if t["allocated"] == 0],
                           goal=goal, used=used, done=done, today=date.today().isoformat())


@app.route("/planner/add", methods=["POST"])
@login_required
def add_task():
    title = request.form.get("title", "").strip()
    subject = request.form.get("subject", "").strip() or "General"
    priority = request.form.get("priority", "medium")
    deadline = request.form.get("deadline", "").strip() or None
    try:
        mins = int(request.form.get("minutes", "45"))
    except ValueError:
        mins = 45
    if deadline and days_left(deadline) is None:
        deadline = None
    if not title:
        flash("Give the task a title.", "error")
        return redirect(url_for("planner"))
    if priority not in PRIORITY_W:
        priority = "medium"
    mins = min(max(mins, 5), 480)
    db = get_db()
    db.execute("""INSERT INTO study_tasks (user_id, title, subject, priority, estimated_mins, deadline,
                  scheduling_score) VALUES (?,?,?,?,?,?,?)""",
               (session["user_id"], title[:120], subject[:60], priority, mins, deadline,
                task_score(priority, deadline)))
    db.commit()
    flash("Task added.", "ok")
    return redirect(url_for("planner"))


@app.route("/task/<int:task_id>/toggle", methods=["POST"])
@login_required
def toggle_task(task_id):
    db = get_db()
    db.execute("""UPDATE study_tasks SET is_completed = 1 - is_completed,
                  completed_at = CASE WHEN is_completed = 0 THEN CURRENT_TIMESTAMP ELSE NULL END
                  WHERE id=? AND user_id=?""", (task_id, session["user_id"]))
    db.commit()
    return redirect(url_for("planner"))


@app.route("/task/<int:task_id>/delete", methods=["POST"])
@login_required
def delete_task(task_id):
    db = get_db()
    db.execute("DELETE FROM study_tasks WHERE id=? AND user_id=?", (task_id, session["user_id"]))
    db.commit()
    return redirect(url_for("planner"))


@app.route("/planner/goal", methods=["POST"])
@login_required
def set_goal():
    try:
        goal = int(request.form.get("goal", "120"))
    except ValueError:
        goal = 120
    goal = min(max(goal, 15), 720)
    db = get_db()
    db.execute("UPDATE users SET daily_goal_mins=? WHERE id=?", (goal, session["user_id"]))
    db.commit()
    flash(f"Daily goal set to {goal} minutes.", "ok")
    return redirect(url_for("planner"))


# ---------- progress analytics and auto plan ----------
def weak_topics(db, uid):
    """Quiz accuracy per topic, weakest first."""
    rows = db.execute(
        """SELECT LOWER(TRIM(q.topic)) AS topic, COUNT(*) AS answered, SUM(a.is_correct) AS correct
           FROM quiz_attempt_answers a
           JOIN quiz_attempts t ON t.id = a.attempt_id
           JOIN quiz_questions q ON q.id = a.question_id
           WHERE t.user_id=? AND q.topic IS NOT NULL AND TRIM(q.topic) != ''
           GROUP BY LOWER(TRIM(q.topic))""", (uid,)).fetchall()
    out = []
    for r in rows:
        acc = round(100 * r["correct"] / r["answered"])
        out.append({"topic": r["topic"].title(), "answered": r["answered"],
                    "correct": r["correct"], "accuracy": acc, "weak": acc < 70})
    out.sort(key=lambda t: (t["accuracy"], -t["answered"]))
    return out


def due_card_count(db, uid):
    return db.execute(
        "SELECT COUNT(*) FROM flashcards WHERE user_id=? AND (next_review IS NULL OR next_review <= ?)",
        (uid, date.today().isoformat())).fetchone()[0]


@app.route("/progress")
@login_required
def progress():
    db, uid = get_db(), session["user_id"]
    topics = weak_topics(db, uid)
    attempts = db.execute(
        """SELECT a.percentage, a.score, a.total_questions, a.completed_at, q.title FROM quiz_attempts a
           JOIN quizzes q ON q.id = a.quiz_id WHERE a.user_id=? ORDER BY a.id DESC LIMIT 8""",
        (uid,)).fetchall()
    avg = db.execute("SELECT AVG(percentage) FROM quiz_attempts WHERE user_id=?", (uid,)).fetchone()[0]
    return render_template("progress.html", topics=topics, attempts=list(reversed(attempts)),
                           avg=round(avg) if avg is not None else None,
                           due=due_card_count(db, uid), weak=[t for t in topics if t["weak"]][:3])


@app.route("/progress/plan", methods=["POST"])
@login_required
def build_plan():
    db, uid = get_db(), session["user_id"]
    created = 0

    def add(title, subject, priority, mins, days):
        nonlocal created
        if db.execute("SELECT 1 FROM study_tasks WHERE user_id=? AND title=? AND is_completed=0",
                      (uid, title)).fetchone():
            return
        deadline = (date.today() + timedelta(days=days)).isoformat()
        db.execute("""INSERT INTO study_tasks (user_id, title, subject, priority, estimated_mins,
                      deadline, scheduling_score) VALUES (?,?,?,?,?,?,?)""",
                   (uid, title, subject, priority, mins, deadline, task_score(priority, deadline)))
        created += 1

    for t in [t for t in weak_topics(db, uid) if t["weak"]][:3]:
        add(f"Review weak topic: {t['topic']}", "Quiz review",
            "high" if t["accuracy"] < 40 else "medium", 30, 2)
    due = due_card_count(db, uid)
    if due:
        add("Review due flashcards", "Flashcards", "medium", min(max(10, due * 2), 60), 1)
    db.commit()
    flash(f"Added {created} task(s) to your planner." if created else
          "Nothing new to add. Take a quiz, or you are already planned.", "ok")
    return redirect(url_for("planner"))


# ---------- flashcards ----------
def generate_cards(text, n=8):
    prompt = (
        f"Create {n} flashcards from the study notes below for a college student. Each card has a "
        "short question or term on the front and a clear, short answer on the back (1-2 sentences). "
        "Use only the notes. Return ONLY a JSON array like "
        '[{"front": "...", "back": "..."}].\n\nNOTES:\n' + ai_text(text))
    raw = gemini(prompt, json_mode=True)
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    try:
        items = json.loads(raw)
    except ValueError:
        raise AIError("The AI answer was not readable. Please try again.")
    if isinstance(items, dict):
        items = items.get("flashcards") or items.get("cards") or []
    cards = [(str(i["front"]).strip(), str(i["back"]).strip()) for i in items
             if isinstance(i, dict) and i.get("front") and i.get("back")]
    if not cards:
        raise AIError("Could not build flashcards. Please try again.")
    return cards


@app.route("/notes/<int:note_id>/flashcards/generate", methods=["POST"])
@login_required
def generate_flashcards(note_id):
    db, uid = get_db(), session["user_id"]
    note = db.execute("SELECT * FROM notes WHERE id=? AND user_id=?", (note_id, uid)).fetchone()
    if not note:
        return render_template("404.html"), 404
    msg = "Flashcards made with AI."
    try:
        cards = generate_cards(clean_text(note["raw_text"]))
    except AIError as e:
        rows = db.execute("SELECT term, definition FROM key_concepts WHERE note_id=? AND definition != ''",
                          (note_id,)).fetchall()
        cards = [(f"What is {r['term']}?", r["definition"]) for r in rows]
        if not cards:
            flash(str(e), "error")
            return redirect(url_for("note_detail", note_id=note_id))
        msg = f"Basic flashcards made from key concepts. AI was not used: {e}"
    cur = db.execute(
        "INSERT INTO flashcard_decks (user_id, note_id, title, description) VALUES (?,?,?,?)",
        (uid, note_id, f"{note['title']} flashcards", f"{len(cards)} cards"))
    for front, back in cards:
        db.execute("INSERT INTO flashcards (deck_id, user_id, front_text, back_text) VALUES (?,?,?,?)",
                   (cur.lastrowid, uid, front, back))
    db.commit()
    flash(msg, "ok")
    return redirect(url_for("deck", deck_id=cur.lastrowid))


@app.route("/flashcards")
@login_required
def flashcards():
    rows = get_db().execute(
        """SELECT d.*, (SELECT COUNT(*) FROM flashcards c WHERE c.deck_id=d.id) AS total,
                  (SELECT COUNT(*) FROM flashcards c WHERE c.deck_id=d.id AND c.review_count>0) AS reviewed,
                  (SELECT COUNT(*) FROM flashcards c WHERE c.deck_id=d.id
                     AND (c.next_review IS NULL OR c.next_review <= ?)) AS due
           FROM flashcard_decks d WHERE d.user_id=? ORDER BY d.id DESC""",
        (date.today().isoformat(), session["user_id"])).fetchall()
    return render_template("flashcards.html", decks=rows)


@app.route("/deck/<int:deck_id>")
@login_required
def deck(deck_id):
    db, uid = get_db(), session["user_id"]
    d = db.execute("SELECT * FROM flashcard_decks WHERE id=? AND user_id=?", (deck_id, uid)).fetchone()
    if not d:
        return render_template("404.html"), 404
    rows = db.execute(
        """SELECT * FROM flashcards WHERE deck_id=? ORDER BY CASE difficulty_rating WHEN 'hard' THEN 0
           WHEN 'medium' THEN 1 ELSE 2 END, id""", (deck_id,)).fetchall()
    today = date.today().isoformat()
    due = [r for r in rows if not r["next_review"] or r["next_review"] <= today]
    later = sorted(r["next_review"] for r in rows if r["next_review"] and r["next_review"] > today)
    study_all = request.args.get("all") == "1"
    chosen = rows if study_all else due
    cards = [{"id": r["id"], "front": r["front_text"], "back": r["back_text"],
              "marked": bool(r["is_bookmarked"])} for r in chosen]
    return render_template("deck.html", deck=d, cards=cards, total=len(rows), due=len(due),
                           next_due=later[0] if later else None, study_all=study_all)


def sm2(ease, reps, interval, rating):
    """SM-2 spaced repetition (the algorithm behind Anki).
    hard = failed recall (q=2), medium = barely recalled (q=3), easy = perfect (q=5)."""
    q = {"hard": 2, "medium": 3, "easy": 5}[rating]
    if q < 3:
        reps, interval = 0, 1
    else:
        reps += 1
        interval = 1 if reps == 1 else 6 if reps == 2 else max(1, round(interval * ease))
    ease = max(1.3, ease + 0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
    return ease, reps, interval


@app.route("/card/<int:card_id>/review", methods=["POST"])
@login_required
def review_card(card_id):
    rating = request.form.get("rating", "medium")
    if rating not in ("easy", "medium", "hard"):
        rating = "medium"
    db = get_db()
    c = db.execute("SELECT * FROM flashcards WHERE id=? AND user_id=?",
                   (card_id, session["user_id"])).fetchone()
    if not c:
        return ("", 404)
    ease, reps, interval = sm2(c["ease_factor"] or 2.5, c["repetitions"] or 0,
                               c["interval_days"] or 0, rating)
    nxt = (date.today() + timedelta(days=interval)).isoformat()
    db.execute("""UPDATE flashcards SET difficulty_rating=?, review_count=review_count+1,
                  last_reviewed_at=CURRENT_TIMESTAMP, ease_factor=?, repetitions=?,
                  interval_days=?, next_review=? WHERE id=?""",
               (rating, ease, reps, interval, nxt, card_id))
    db.commit()
    return ("", 204)


@app.route("/card/<int:card_id>/bookmark", methods=["POST"])
@login_required
def bookmark_card(card_id):
    db = get_db()
    db.execute("UPDATE flashcards SET is_bookmarked = 1 - is_bookmarked WHERE id=? AND user_id=?",
               (card_id, session["user_id"]))
    db.commit()
    return ("", 204)


@app.route("/deck/<int:deck_id>/delete", methods=["POST"])
@login_required
def delete_deck(deck_id):
    db = get_db()
    db.execute("DELETE FROM flashcard_decks WHERE id=? AND user_id=?", (deck_id, session["user_id"]))
    db.commit()
    flash("Deck deleted.", "ok")
    return redirect(url_for("flashcards"))


# ---------- Ask my notes (retrieval-augmented generation) ----------
import math

_SPLIT = r"[^\s.,;:!?()\[\]{}\"'<>/\\|*+=@#$%^&~`\u2018\u2019\u201c\u201d-]+"


def search_tokens(text):
    """Words for retrieval. Works for English and Indian-language scripts."""
    out = []
    for t in re.findall(_SPLIT, text.lower()):
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        if len(t) > 1 and t not in STOPWORDS:
            out.append(t)
    return out


def build_chunks(db, uid, size=120, stride=100):
    """Cut every note into overlapping ~120-word passages."""
    chunks = []
    for n in db.execute("SELECT id, title, raw_text FROM notes WHERE user_id=?", (uid,)).fetchall():
        words = clean_text(n["raw_text"]).split()
        for start in range(0, max(len(words), 1), stride):
            piece = " ".join(words[start:start + size])
            if len(piece) > 20:
                chunks.append({"note_id": n["id"], "title": n["title"], "text": piece,
                               "tokens": search_tokens(piece)})
            if start + size >= len(words):
                break
    return chunks


def bm25_rank(query, chunks, k=5, k1=1.5, b=0.75):
    """BM25: a classic ranking function used by search engines."""
    q = set(search_tokens(query))
    if not q or not chunks:
        return []
    n = len(chunks)
    avgdl = sum(len(c["tokens"]) for c in chunks) / n or 1
    df = {t: sum(1 for c in chunks if t in c["tokens"]) for t in q}
    scored = []
    for c in chunks:
        dl, score = len(c["tokens"]), 0.0
        for t in q:
            tf = c["tokens"].count(t)
            if tf:
                idf = math.log((n - df[t] + 0.5) / (df[t] + 0.5) + 1)
                score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * dl / avgdl))
        if score > 0:
            scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    return [dict(c, score=round(sc, 2)) for sc, c in scored[:k]]


@app.route("/ask", methods=["GET", "POST"])
@login_required
def ask_notes():
    db, uid = get_db(), session["user_id"]
    if request.method == "POST":
        question = request.form.get("question", "").strip()[:500]
        if not question:
            flash("Type a question first.", "error")
            return redirect(url_for("ask_notes"))
        chunks = build_chunks(db, uid)
        if not chunks:
            flash("Add some notes first. Then you can ask questions across all of them.", "error")
            return redirect(url_for("ask_notes"))
        hits = bm25_rank(question, chunks)
        sources = [{"n": i + 1, "note_id": h["note_id"], "title": h["title"],
                    "snippet": h["text"][:240]} for i, h in enumerate(hits)]
        used_ai = 1
        if not hits:
            answer, used_ai = "I could not find anything about this in your notes.", 0
        else:
            excerpts = "\n\n".join(f"[{h_i + 1}] (from '{h['title']}') {h['text']}" for h_i, h in enumerate(hits))
            prompt = ("You are a study assistant. Answer the student's question using ONLY the numbered "
                      "excerpts from their own notes. Cite the excerpts you used like [1] or [2]. If the "
                      "excerpts do not contain the answer, say you could not find it in their notes and "
                      "do not guess. Keep the answer clear and short.\n\nEXCERPTS:\n" + excerpts +
                      "\n\nQUESTION: " + question)
            try:
                answer = gemini(prompt)
            except AIError as e:
                answer, used_ai = f"AI is not available right now ({e}). Here are the most relevant passages from your notes.", 0
        db.execute("INSERT INTO chat_history (user_id, question, answer, sources, used_ai) VALUES (?,?,?,?,?)",
                   (uid, question, answer, json.dumps(sources), used_ai))
        db.commit()
        return redirect(url_for("ask_notes"))
    rows = db.execute("SELECT * FROM chat_history WHERE user_id=? ORDER BY id DESC LIMIT 10", (uid,)).fetchall()
    history = [dict(r, sources=json.loads(r["sources"] or "[]")) for r in rows]
    note_count = db.execute("SELECT COUNT(*) FROM notes WHERE user_id=?", (uid,)).fetchone()[0]
    return render_template("ask.html", history=history, note_count=note_count)


@app.route("/ask/clear", methods=["POST"])
@login_required
def clear_chat():
    db = get_db()
    db.execute("DELETE FROM chat_history WHERE user_id=?", (session["user_id"],))
    db.commit()
    flash("Chat history cleared.", "ok")
    return redirect(url_for("ask_notes"))


# ---------- AI: doubt chat ----------
@app.route("/notes/<int:note_id>/ask", methods=["POST"])
@login_required
def ask_note(note_id):
    note = get_db().execute("SELECT * FROM notes WHERE id=? AND user_id=?",
                            (note_id, session["user_id"])).fetchone()
    if not note:
        return render_template("404.html"), 404
    question = request.form.get("question", "").strip()
    if not question:
        flash("Type a question first.", "error")
        return redirect(url_for("note_detail", note_id=note_id))
    prompt = ("You are a friendly tutor helping a college student. Answer the question using the "
              "study notes below. If the notes do not cover it, say so, then give a short helpful "
              "explanation. Keep it simple and clear.\n\nNOTES:\n" + ai_text(note["raw_text"]) +
              "\n\nQUESTION: " + question[:1000])
    try:
        answer = gemini(prompt)
    except AIError as e:
        flash(str(e), "error")
        return redirect(url_for("note_detail", note_id=note_id))
    return note_detail(note_id, question=question, answer=answer)


@app.errorhandler(413)
def too_large(_e):
    flash("File is too large. Maximum size is 10 MB.", "error")
    return redirect(url_for("upload_note"))


if __name__ == "__main__":
    init_db()
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    app.run(debug=True)
