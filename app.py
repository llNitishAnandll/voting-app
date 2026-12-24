import os
from flask import Flask, redirect, request, render_template_string
import redis

app = Flask(__name__)

# Settings come from environment variables (ConfigMap / Secret later)
QUESTION = os.environ.get("POLL_QUESTION", "Best cloud provider?")
OPTIONS = os.environ.get("POLL_OPTIONS", "AWS,Azure,GCP,Oracle,Alibaba").split(",")
RELEASE = os.environ.get("APP_RELEASE", "dev")

r = redis.Redis(
    host=os.environ.get("REDIS_HOST", "redis"),
    port=6379,
    password=os.environ.get("REDIS_PASSWORD") or None,   # set later via a Secret
    socket_timeout=3,
)

PAGE = """
<h1>{{ question }}</h1>
{% for opt in options %}
  <form method="post" action="/vote" style="display:inline">
    <button name="option" value="{{ opt }}">{{ opt }}</button>
  </form>
{% endfor %}
<p><a href="/results">See results</a></p>
<small>release {{ release }}</small>
"""

RESULTS = """
<h1>Results: {{ question }}</h1>
<ul>{% for opt, n in votes %}<li>{{ opt }}: {{ n }}</li>{% endfor %}</ul>
<p><a href="/">Vote again</a></p>
<small>release {{ release }}</small>
"""

@app.route("/")
def index():
    return render_template_string(PAGE, question=QUESTION, options=OPTIONS, release=RELEASE)

@app.route("/vote", methods=["POST"])
def vote():
    option = request.form.get("option")
    if option in OPTIONS:
        r.hincrby("votes", option, 1)        # add 1 to that option's count in Redis
    return redirect("/results")

@app.route("/results")
def results():
    counts = r.hgetall("votes")
    votes = [(opt, int(counts.get(opt.encode(), 0))) for opt in OPTIONS]
    return render_template_string(RESULTS, question=QUESTION, votes=votes, release=RELEASE)

@app.route("/health")
def health():
    return "OK", 200                         # no Redis, no votes: safe for probes

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
