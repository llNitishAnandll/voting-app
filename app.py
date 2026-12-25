import os
from flask import Flask, redirect, request, render_template_string
import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

app = Flask(__name__)

# Settings come from environment variables (ConfigMap / Secret later)
QUESTION = os.environ.get("POLL_QUESTION", "Best cloud provider?")
OPTIONS = os.environ.get("POLL_OPTIONS", "AWS,Azure,GCP,Oracle,Alibaba").split(",")
RELEASE = os.environ.get("APP_RELEASE", "dev")

r = redis.Redis(
    host=os.environ.get("REDIS_HOST", "redis"),
    port=6379,
    password=os.environ.get("REDIS_PASSWORD") or None,   # set later via a Secret
    socket_connect_timeout=2,
    socket_timeout=2,
    retry=Retry(NoBackoff(), 0),
)

BASE_STYLE = """
<script>
  try {
    if (localStorage.getItem('theme') === 'dark') {
      document.documentElement.dataset.theme = 'dark';
    }
  } catch (error) {
    console.warn('Theme preference could not be loaded:', error);
  }
  document.addEventListener('DOMContentLoaded', () => {
    const toggle = document.querySelector('.theme-toggle');
    if (!toggle) return;
    const updateToggle = () => {
      const dark = document.documentElement.dataset.theme === 'dark';
      toggle.setAttribute('aria-pressed', String(dark));
      toggle.textContent = dark ? 'Light mode' : 'Dark mode';
    };
    updateToggle();
    toggle.hidden = false;
    toggle.addEventListener('click', () => {
      const theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = theme;
      updateToggle();
      try {
        localStorage.setItem('theme', theme);
      } catch (error) {
        console.warn('Theme preference could not be saved:', error);
      }
    });
  });
</script>
<style>
  :root {
    --ink: #172033;
    --muted: #6f7890;
    --line: #e7e9f0;
    --purple: #6957dc;
    --purple-dark: #5543c5;
    --primary: #6957dc;
    --primary-hover: #5543c5;
    --page: #f7f8fc;
    --card: rgba(255,255,255,.96);
    --card-border: rgba(220,223,233,.95);
    --surface: #fff;
    --badge: #f4f5f9;
    --track: #eeeef4;
  }
  :root[data-theme="dark"] {
    color-scheme: dark;
    --ink: #edf0fa;
    --muted: #b6bfd5;
    --line: #39435c;
    --purple: #c1b6ff;
    --purple-dark: #ded8ff;
    --primary: #5543c5;
    --primary-hover: #4535a7;
    --page: #111624;
    --card: #1c2435;
    --card-border: #39435c;
    --surface: #252e42;
    --badge: #303a50;
    --track: #39435c;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    min-height: 100vh;
    font-family: Inter, ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    color: var(--ink);
    background:
      radial-gradient(circle at 15% 15%, rgba(105,87,220,.10), transparent 24rem),
      radial-gradient(circle at 85% 85%, rgba(63,191,169,.10), transparent 22rem),
      var(--page);
  }
  .shell {
    min-height: 100vh;
    display: grid;
    place-items: center;
    padding: 32px 20px;
  }
  .card {
    width: min(720px, 100%);
    overflow: hidden;
    background: var(--card);
    border: 1px solid var(--card-border);
    border-radius: 24px;
    box-shadow: 0 20px 60px rgba(31,38,71,.10);
  }
  .topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 20px 28px;
    border-bottom: 1px solid var(--line);
  }
  .brand { display: flex; align-items: center; gap: 10px; font-weight: 750; }
  .brand-mark {
    width: 34px; height: 34px; display: grid; place-items: center;
    border-radius: 10px; color: white;
    background: linear-gradient(135deg, #7968e8, #5543c5);
  }
  .release {
    padding: 7px 10px; border-radius: 999px;
    color: var(--muted); background: var(--badge);
    font-size: 12px; font-weight: 700;
  }
  .header-actions { display: flex; align-items: center; gap: 8px; }
  .theme-toggle {
    padding: 7px 10px; border: 1px solid var(--line); border-radius: 999px;
    color: var(--ink); background: var(--surface);
    font: inherit; font-size: 12px; font-weight: 700; cursor: pointer;
  }
  .theme-toggle:focus-visible { outline: 2px solid var(--purple); outline-offset: 3px; }
  .content { padding: 38px 42px 42px; }
  .eyebrow {
    margin: 0 0 10px; color: var(--purple);
    font-size: 12px; font-weight: 800;
    letter-spacing: .12em; text-transform: uppercase;
  }
  h1 { margin: 0; font-size: clamp(28px, 5vw, 42px); line-height: 1.12; letter-spacing: -.035em; }
  .subtitle { margin: 12px 0 28px; color: var(--muted); }
  .options { display: grid; gap: 12px; }
  .vote-form { margin: 0; }
  .vote-button {
    position: relative; width: 100%; display: flex; align-items: center; gap: 14px;
    min-height: 68px; padding: 12px 16px;
    color: var(--ink); background: var(--surface);
    border: 1px solid var(--line); border-radius: 14px;
    font: inherit; font-weight: 750; cursor: pointer;
    transition: transform .16s ease, border-color .16s ease, box-shadow .16s ease;
  }
  .vote-button:hover {
    transform: translateY(-2px);
    border-color: #bbb3ef;
    box-shadow: 0 10px 24px rgba(105,87,220,.10);
  }
  .vote-button.is-submitting {
    z-index: 1;
    color: #fff;
    border-color: var(--purple);
    background: linear-gradient(110deg, #5743c6, #8b79ee);
    animation: vote-pop .7s ease both;
  }
  .vote-button.is-submitting .provider-icon {
    background: rgba(255,255,255,.22);
    animation: icon-pop .7s ease both;
  }
  .vote-button.is-submitting .arrow { color: #fff; }
  .options.is-submitting .vote-button:not(.is-submitting) { opacity: .5; }
  .spark {
    position: absolute; left: 50%; top: 50%;
    width: 8px; height: 8px; border-radius: 2px;
    background: var(--color); pointer-events: none;
    animation: sparkle .7s ease-out both;
  }
  @keyframes vote-pop {
    0% { transform: scale(1); box-shadow: 0 0 0 0 rgba(105,87,220,.35); }
    40% { transform: scale(1.025); box-shadow: 0 0 0 12px rgba(105,87,220,.12); }
    100% { transform: scale(1); box-shadow: 0 0 0 20px rgba(105,87,220,0); }
  }
  @keyframes icon-pop {
    40% { transform: rotate(-12deg) scale(1.15); }
    75% { transform: rotate(6deg) scale(1); }
  }
  @keyframes sparkle {
    0% { opacity: 0; transform: translate(-50%, -50%) scale(.3); }
    20% { opacity: 1; }
    100% { opacity: 0; transform: translate(var(--x), var(--y)) rotate(150deg) scale(1); }
  }
  .provider-icon {
    width: 44px; height: 44px; flex: 0 0 44px;
    display: grid; place-items: center;
    border-radius: 12px; color: #fff;
    background: linear-gradient(135deg, #8171e7, #5747c7);
    font-size: 14px; letter-spacing: -.02em;
  }
  .arrow { margin-left: auto; color: #a6acc0; font-size: 20px; }
  .footer-actions {
    display: flex; align-items: center; justify-content: space-between;
    margin-top: 28px; padding-top: 22px; border-top: 1px solid var(--line);
  }
  .results-link {
    color: var(--purple); font-weight: 750; text-decoration: none;
  }
  .results-link:hover { color: var(--purple-dark); }
  .total { color: var(--muted); font-size: 13px; }
  .result-list { display: grid; gap: 18px; margin-top: 30px; }
  .result-row { display: grid; gap: 8px; }
  .result-meta { display: flex; justify-content: space-between; align-items: baseline; }
  .result-name { font-weight: 750; }
  .result-count { color: var(--muted); font-size: 13px; }
  .track { height: 11px; overflow: hidden; border-radius: 999px; background: var(--track); }
  .bar {
    height: 100%; min-width: 3px; border-radius: inherit;
    background: linear-gradient(90deg, #7968e8, #9c91ea);
  }
  .primary {
    display: inline-flex; align-items: center; justify-content: center;
    padding: 12px 16px; border-radius: 12px;
    color: white; background: var(--primary); text-decoration: none;
    font-weight: 750;
  }
  .primary:hover { background: var(--primary-hover); }
  @media (max-width: 560px) {
    .shell { padding: 0; }
    .card { min-height: 100vh; border: 0; border-radius: 0; }
    .topbar { padding: 18px 20px; }
    .content { padding: 34px 20px; }
  }
  @media (prefers-reduced-motion: reduce) {
    .vote-button, .vote-button.is-submitting, .vote-button.is-submitting .provider-icon, .spark {
      animation: none; transition: none;
    }
    .vote-button:hover { transform: none; }
  }
</style>
"""

PAGE = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{{ question }}</title>
  {{ base_style | safe }}
</head>
<body>
  <main class="shell">
    <section class="card">
      <header class="topbar">
        <div class="brand"><span class="brand-mark">V</span> Vote</div>
        <div class="header-actions">
          <button class="theme-toggle" type="button" aria-pressed="false" hidden>Dark mode</button>
          <span class="release">Release {{ release }}</span>
        </div>
      </header>
      <div class="content">
        <p class="eyebrow">Community poll</p>
        <h1>{{ question }}</h1>
        <p class="subtitle">Choose the option that works best for you.</p>
        <div class="options">
          {% for opt in options %}
            <form class="vote-form" method="post" action="/vote">
              <button class="vote-button" name="option" value="{{ opt }}" type="submit">
                <span class="provider-icon">{{ opt[:2] | upper }}</span>
                <span>{{ opt }}</span>
                <span class="arrow" aria-hidden="true">›</span>
              </button>
            </form>
          {% endfor %}
        </div>
        <div class="footer-actions">
          <span class="total" id="vote-status" aria-live="polite">One vote per submission</span>
          <a class="results-link" href="/results">View live results →</a>
        </div>
      </div>
    </section>
  </main>
  <script>
    const options = document.querySelector('.options');
    const status = document.querySelector('#vote-status');
    let submittingForm = null;
    let readyToSubmit = false;
    let submissionTimer;

    document.querySelectorAll('.vote-form').forEach((form) => {
      form.addEventListener('submit', (event) => {
        if (form === submittingForm && readyToSubmit) return;
        if (submittingForm) {
          event.preventDefault();
          return;
        }
        const button = event.submitter;
        if (!button || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

        event.preventDefault();
        submittingForm = form;
        options.classList.add('is-submitting');
        button.classList.add('is-submitting');
        status.textContent = 'Sending your vote…';

        const sparks = [
          ['-130px', '-55px', '#ffbc68'], ['-95px', '-75px', '#c5baff'],
          ['-50px', '-65px', '#78d9c2'], ['25px', '-70px', '#ffb9cf'],
          ['80px', '-65px', '#ffbc68'], ['125px', '-40px', '#c5baff'],
          ['-105px', '48px', '#78d9c2'], ['95px', '48px', '#ffb9cf'],
        ];
        sparks.forEach(([x, y, color]) => {
          const spark = document.createElement('span');
          spark.className = 'spark';
          spark.setAttribute('aria-hidden', 'true');
          spark.style.setProperty('--x', x);
          spark.style.setProperty('--y', y);
          spark.style.setProperty('--color', color);
          button.appendChild(spark);
        });

        submissionTimer = window.setTimeout(() => {
          readyToSubmit = true;
          form.requestSubmit(button);
        }, 700);
      });
    });

    window.addEventListener('pagehide', () => window.clearTimeout(submissionTimer));
    window.addEventListener('pageshow', () => {
      submittingForm = null;
      readyToSubmit = false;
      options.classList.remove('is-submitting');
      document.querySelectorAll('.vote-button.is-submitting').forEach((button) => {
        button.classList.remove('is-submitting');
        button.querySelectorAll('.spark').forEach((spark) => spark.remove());
      });
      status.textContent = 'One vote per submission';
    });
  </script>
</body>
</html>
"""

RESULTS = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Results: {{ question }}</title>
  {{ base_style | safe }}
</head>
<body>
  <main class="shell">
    <section class="card">
      <header class="topbar">
        <div class="brand"><span class="brand-mark">V</span> Vote</div>
        <div class="header-actions">
          <button class="theme-toggle" type="button" aria-pressed="false" hidden>Dark mode</button>
          <span class="release">Release {{ release }}</span>
        </div>
      </header>
      <div class="content">
        <p class="eyebrow">Live results</p>
        <h1>{{ question }}</h1>
        <p class="subtitle">{{ total }} {{ 'vote' if total == 1 else 'votes' }} cast</p>
        <div class="result-list">
          {% for opt, count, percent in votes %}
            <div class="result-row">
              <div class="result-meta">
                <span class="result-name">{{ opt }}: {{ count }}</span>
                <span class="result-count">{{ percent }}%</span>
              </div>
              <div class="track"><div class="bar" style="width: {{ percent }}%"></div></div>
            </div>
          {% endfor %}
        </div>
        <div class="footer-actions">
          <a class="results-link" href="/">← Back to poll</a>
          <a class="primary" href="/">Cast another vote</a>
        </div>
      </div>
    </section>
  </main>
</body>
</html>
"""

@app.errorhandler(redis.exceptions.RedisError)
def redis_unavailable(error):
    app.logger.error("Redis request failed", exc_info=error)
    if request.endpoint == "vote":
        message = "We couldn't confirm whether your vote was recorded. Please check the results before trying again."
    else:
        message = "Results are temporarily unavailable. Please try again later."
    return render_template_string("""
        <!doctype html>
        <html lang="en">
        <head>
          <meta charset="utf-8">
          <meta name="viewport" content="width=device-width, initial-scale=1">
          <title>Service unavailable</title>
          {{ base_style | safe }}
        </head>
        <body>
          <main class="shell">
            <section class="card">
              <header class="topbar">
                <div class="brand"><span class="brand-mark">V</span> Vote</div>
                <button class="theme-toggle" type="button" aria-pressed="false" hidden>Dark mode</button>
              </header>
              <div class="content">
                <h1>Service unavailable</h1>
                <p class="subtitle">{{ message }}</p>
                <a class="results-link" href="/">Back to poll</a>
              </div>
            </section>
          </main>
        </body>
        </html>
    """, base_style=BASE_STYLE, message=message), 503

@app.route("/")
def index():
    return render_template_string(PAGE, base_style=BASE_STYLE, question=QUESTION, options=OPTIONS, release=RELEASE)

@app.route("/vote", methods=["POST"])
def vote():
    option = request.form.get("option")
    if option in OPTIONS:
        r.hincrby("votes", option, 1)        # add 1 to that option's count in Redis
    return redirect("/results")

@app.route("/results")
def results():
    counts = r.hgetall("votes")
    raw_votes = [(opt, int(counts.get(opt.encode(), 0))) for opt in OPTIONS]
    total = sum(count for _, count in raw_votes)
    votes = [
        (opt, count, round((count / total * 100) if total else 0))
        for opt, count in raw_votes
    ]
    return render_template_string(
        RESULTS,
        base_style=BASE_STYLE,
        question=QUESTION,
        votes=votes,
        total=total,
        release=RELEASE,
    )

@app.route("/health")
def health():
    return "OK", 200                         # no Redis, no votes: safe for probes

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
