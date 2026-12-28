#!/usr/bin/env python3
"""The fast tests of jiku flow: the scripts and the installer, on throwaway copies, with no Jiku and no
model. Standard library only.

    python3 contributing/tests/run.py            # everything (~30 s)
    python3 contributing/tests/run.py scripts    # only the tests whose name contains "scripts"

Each test builds a temporary repository from a fixture of contributing/fixtures/, runs jflow.py (or
install.sh) there, and checks the result. Jiku is never called: JFLOW_JIKU_DRY_RUN=1 and the commands that
would read it run with --offline or are not run. See contributing/testing.md.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "contributing" / "fixtures"
CLAUDE = ROOT / ".claude"
sys.path.insert(0, str(CLAUDE / "scripts"))
sys.dont_write_bytecode = True

TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


class Fail(Exception):
    pass


def check(cond, msg):
    if not cond:
        raise Fail(msg)


def sh(cmd, cwd, env=None, ok=(0,)):
    e = dict(os.environ, JFLOW_JIKU_DRY_RUN="1", GIT_CONFIG_GLOBAL="/dev/null", PYTHONDONTWRITEBYTECODE="1",
             **(env or {}))
    r = subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str), capture_output=True, text=True, env=e)
    if ok is not None and r.returncode not in ok:
        raise Fail(f"`{cmd}` exited {r.returncode}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return r


def git_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    sh("git init -q && git -c user.email=t@t -c user.name=t commit -q --allow-empty -m init", path)
    return path


def product(tmp, fixture, language=None):
    """A product repository with jiku flow (copied, not installed) and the fixture's closed discovery."""
    ws = git_repo(tmp / fixture)
    shutil.copytree(CLAUDE, ws / ".claude", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(FIXTURES / fixture / "discovery", ws / "_jflow" / "discovery")
    if language:
        (ws / "_jflow" / "project.yaml").write_text(
            f"language: {language}\njiku:\n  project_id: 1\n  instance: dev\n", encoding="utf-8")
    return ws


def jflow(ws, *args, ok=(0,)):
    env = {"TMPDIR": str(ws.parent / f"tmp-{ws.name}")}
    Path(env["TMPDIR"]).mkdir(exist_ok=True)
    return sh([sys.executable, ".claude/scripts/jflow.py", *args], ws, env, ok)


def codes(text):
    """The observation codes in a check's output: {"S8", "P1", …}."""
    return set(re.findall(r"\[([A-Z]\d+)\]", text)) | ({"P1"} if " P1 " in text else set())


def plan_drafts(ws):
    d = Path(ws.parent / f"tmp-{ws.name}")
    return sorted(d.rglob("plan/part-*.md"))


# ---------- scripts ----------

@test
def scripts_discovery_check_turnero():
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        r = jflow(ws, "discovery-check", ok=(0, 1))
        check(codes(r.stdout) <= {"C6"}, f"unexpected observations:\n{r.stdout}")


@test
def scripts_base_definition_turnero():
    """def-base writes an English-structured definition that def-check accepts (only pending placeholders)."""
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        jflow(ws, "init-project", "--project-id", "1", "--instance", "dev", "--dry-run-jiku")
        jflow(ws, "def-base")
        r = jflow(ws, "def-check", ok=(0, 1))
        check(codes(r.stdout) <= {"D2", "H2"}, f"unexpected observations:\n{r.stdout}")
        prd = ws / "_jflow" / "prd"
        check("## Product" in (prd / "decisions.md").read_text(), "decisions.md has no English «## Product»")
        check("| Origin |" in (prd / "parameters.md").read_text(), "parameters.md has no «Origin» column")
        check((ws / "docs" / "operacion.md").exists(), "init-project did not copy the Spanish operations guide")
        check(jflow(ws, "next-id", "DEC", "--offline").stdout.strip() == "DEC-09", "next-id DEC is not DEC-09")


@test
def scripts_plan_turnero_es_and_en():
    """The plan drafts: Spanish structure by default, English with language: en; the same observations."""
    found = {}
    with tempfile.TemporaryDirectory() as t:
        for lang in ("es", "en"):
            ws = product(Path(t) / lang, "turnero", language=lang)
            jflow(ws, "plan-build", "--plan", str(FIXTURES / "turnero" / "plan.json"))
            drafts = plan_drafts(ws)
            check(len(drafts) == 4, f"{lang}: expected 4 drafts, found {len(drafts)}")
            text = drafts[1].read_text(encoding="utf-8")
            head, crit = ("# Alcance", "| Cambio | ID | Criterio |") if lang == "es" else \
                         ("# Scope", "| Change | ID | Criterion |")
            check(head in text and crit in text, f"{lang}: the draft structure is not in {lang}")
            r = jflow(ws, "plan-check", ok=(0, 1))
            found[lang] = sorted(re.findall(r"^part (\d+): \[?([A-Z]\d+)", r.stdout, re.M))
    check(found["es"] == found["en"], f"plan-check differs between es and en:\n{found}")
    check({c for _, c in found["es"]} <= {"S8", "S10", "P1"}, f"unexpected codes: {found['es']}")


@test
def scripts_plan_other_fixtures():
    """Every fixture with a plan builds and checks without crashing."""
    with tempfile.TemporaryDirectory() as t:
        for fx in sorted(p.name for p in FIXTURES.iterdir() if (p / "plan.json").exists()):
            ws = product(Path(t), fx)
            jflow(ws, "discovery-check", ok=(0, 1))
            jflow(ws, "plan-build", "--plan", str(FIXTURES / fx / "plan.json"))
            jflow(ws, "plan-check", ok=(0, 1))
            check(plan_drafts(ws), f"{fx}: no drafts")


@test
def scripts_language_roundtrip():
    """Specification drafts, amend, the status line and the CHANGELOG in both languages."""
    from jflowlib import jiku as J
    from jflowlib import spec as S
    from jflowlib import workflow as W
    from jflowlib.repo import Repo
    for lang in ("es", "en"):
        sp = S.Spec(5, S.empty(lang))
        back = S.parse_draft(S.render_draft(sp, lang), 5)
        check(back.fields == sp.fields, f"{lang}: a draft does not read back")
        a = S.amend(sp, [{"Change": "add", "ID": "CAN-09", "Criterion": "x"}], lang)
        rows = a.criteria()[0]
        check(a.decided() == ["CAN-09"] and rows[-1]["ID"] == "CAN-09", f"{lang}: amend")
        line = J.spec_line(J.SPEC_READY, lang)
        check(J.spec_status({"description": "x\n\n" + line}) == J.SPEC_READY, f"{lang}: spec line")
    with tempfile.TemporaryDirectory() as t:
        repo = git_repo(Path(t) / "r")
        (repo / "_jflow").mkdir()
        for lang, added in (("es", "### Agregado"), ("en", "### Added")):
            (repo / "_jflow" / "project.yaml").write_text(f"language: {lang}\n")
            (repo / "CHANGELOG.md").write_text("# Changelog\n\n## [Sin publicar]\n\n")
            sec = W.changelog(Repo(repo), "1.0.0", [{"id": 8, "title": "x", "type": "funcionalidad"}], write=False)
            check(added in sec, f"{lang}: CHANGELOG heading")


@test
def scripts_branch_base():
    """`base set` makes new requirement branches start from a batch branch; git-check accepts standing on it;
    `branch --from` overrides it; each branch remembers its base."""
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        sh("git branch -m dev && git switch -q -c fixes && "
           "git -c user.email=t@t -c user.name=t commit -q --allow-empty -m batch", ws)
        r = jflow(ws, "git-check", "--mode", "implement", ok=(0, 1))
        check("OTHER_BRANCH" in r.stdout, f"on fixes without a base, git-check should say OTHER_BRANCH:\n{r.stdout}")
        jflow(ws, "base", "set", "fixes")
        r = jflow(ws, "git-check", "--mode", "implement", ok=(0, 1))
        check("OTHER_BRANCH" not in r.stdout, f"on the recorded base, git-check still says OTHER_BRANCH:\n{r.stdout}")
        r = jflow(ws, "branch", "5", "login fix")
        check("from fixes" in r.stdout, f"branch was not cut from the base:\n{r.stdout}")
        tip = sh("git rev-parse fixes", ws).stdout.strip()
        check(sh("git merge-base HEAD fixes", ws).stdout.strip() == tip, "feat/5 does not start at fixes")
        check("base of «feat/5-login-fix»: fixes" in jflow(ws, "base").stdout, "the branch does not remember its base")
        sh("git switch -q fixes", ws)
        r = jflow(ws, "branch", "6", "other", "--from", "dev")
        check("from" not in r.stdout, f"--from dev should cut a plain branch:\n{r.stdout}")
        check("base of «feat/6-other»: dev" in jflow(ws, "base").stdout, "--from dev is not remembered as dev")
        sh("git switch -q fixes && git -c user.email=t@t -c user.name=t commit -q --allow-empty -m 'fix: x (#41)'", ws)
        probe = ("import sys; sys.path.insert(0, '.claude/scripts'); from jflowlib.repo import Repo; "
                 "from jflowlib.spec import merged_in_integration as m; print(m(Repo('.'), 41), m(Repo('.'), 42))")
        out = sh([sys.executable, "-c", probe], ws, {"TMPDIR": str(ws.parent / f"tmp-{ws.name}")}).stdout.split()
        check(out == ["True", "False"], f"merged in the recorded base: expected #41 built and #42 not, got {out}")
        jflow(ws, "base", "clear")
        check("base for new branches: dev" in jflow(ws, "base").stdout, "base clear did not go back to dev")


FAKE_DOCKER = """#!/usr/bin/env python3
import json, os, sys
p = os.environ["FAKE_DOCKER_STATE"]
st = json.load(open(p))
a = sys.argv[1:]
if a[:2] == ["ps", "-a"]:
    for c in st:
        print(json.dumps({"ID": c["id"], "Names": c["name"], "State": c["state"], "CreatedAt": "now",
                          "Labels": c.get("labels", "")}))
elif a[:1] == ["rm"]:
    st = [c for c in st if c["id"] != a[-1]]
    json.dump(st, open(p, "w"))
else:
    sys.exit(1)
"""


@test
def scripts_run_cleanup():
    """run-end brings down what the run brought up, removes the repo's leftovers and reports the rest."""
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        state = Path(t) / "docker.json"
        fake = Path(t) / "docker"
        fake.write_text(FAKE_DOCKER, encoding="utf-8")
        fake.chmod(0o755)
        ours = f"com.docker.compose.project=x,com.docker.compose.project.working_dir={ws.resolve()}"
        state.write_text(json.dumps([{"id": "other1", "name": "laverap-db", "state": "running"}]))
        (ws / "Makefile").write_text(
            "down:\n\tpython3 -c \"import json,os; p=os.environ['FAKE_DOCKER_STATE']; s=json.load(open(p)); "
            "json.dump([c for c in s if not (c.get('ours') and c['state']=='running')], open(p,'w'))\"\n")
        env = {"JFLOW_DOCKER": str(fake), "FAKE_DOCKER_STATE": str(state)}
        run = lambda *args, ok=(0,): sh([sys.executable, ".claude/scripts/jflow.py", *args], ws,
                                        dict(env, TMPDIR=str(Path(t) / "tmp")), ok)
        (Path(t) / "tmp").mkdir()
        check("the stack is down" in run("run-start", "7").stdout, "run-start did not see the stack down")
        state.write_text(json.dumps([
            {"id": "other1", "name": "laverap-db", "state": "running"},
            {"id": "web1", "name": "x-web-1", "state": "running", "labels": ours, "ours": True},
            {"id": "tdb1", "name": "x-testdb-1", "state": "exited", "labels": ours, "ours": True},
            {"id": "new1", "name": "pg-ephemeral", "state": "running"}]))
        r = run("run-end", "7", ok=(1,))
        left = {c["id"] for c in json.loads(state.read_text())}
        check(left == {"other1", "new1"}, f"run-end left {left}:\n{r.stdout}")
        check("make down: ok" in r.stdout and "NOT OURS? pg-ephemeral" in r.stdout, f"unexpected report:\n{r.stdout}")
        check("laverap" not in r.stdout, "a container that existed before the run was reported")
        r = run("run-end", "7", "--not-ours", "new1")
        check("as the run found it" in r.stdout, f"run-end with --not-ours is not clean:\n{r.stdout}")


CONTRACT = """openapi: 3.1.0
info:
  title: api
  version: 1.0.0
paths:
  /logins:
    post:
      operationId: login
      x-requirements: [ACC-01]
      x-origin: '{origin}'
      responses:
        '200':
          description: ok
"""


@test
def scripts_def_check_requirement():
    """def-check --requirement: a new operation without x-origin '#id' and a new e2e test testing.md does not
    name are observations; fixed, they are gone."""
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        jflow(ws, "init-project", "--project-id", "1", "--instance", "dev", "--dry-run-jiku")
        jflow(ws, "def-base")
        sh("git branch -m dev && git add -A && git -c user.email=t@t -c user.name=t commit -q -m base", ws)
        jflow(ws, "branch", "9", "login")
        api = ws / "_jflow" / "apis" / "api.openapi.yaml"
        api.parent.mkdir(parents=True, exist_ok=True)
        api.write_text(CONTRACT.format(origin="initial"), encoding="utf-8")
        e2e = ws / "services" / "api" / "e2e" / "login.spec.ts"
        e2e.parent.mkdir(parents=True)
        e2e.write_text("test('[ACC-01] logs in', () => {})\n", encoding="utf-8")
        sh("git add -A && git -c user.email=t@t -c user.name=t commit -q -m work", ws)
        out = jflow(ws, "def-check", "--requirement", "9", ok=(0, 1)).stdout
        check("[R1]" in out and "login is new" in out, f"no R1 for the new operation:\n{out}")
        check("[R3] services/api/e2e/login.spec.ts" in out, f"no R3 for the new e2e test:\n{out}")
        api.write_text(CONTRACT.format(origin="#9"), encoding="utf-8")
        tm = ws / "_jflow" / "prd" / "architecture" / "testing.md"
        tm.parent.mkdir(parents=True, exist_ok=True)
        tm.write_text((tm.read_text(encoding="utf-8") if tm.exists() else "") + "\nLogin: `login.spec.ts`\n",
                      encoding="utf-8")
        out = jflow(ws, "def-check", "--requirement", "9", ok=(0, 1)).stdout
        check("[R1]" not in out and "[R3]" not in out, f"R1/R3 still there after fixing:\n{out}")


@test
def scripts_verdict_staleness():
    """The MR text warns when the verdict does not cover HEAD: no «Verified at», or code changed after it."""
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        sh("git add -A && git -c user.email=t@t -c user.name=t commit -q -m product", ws)
        head = sh("git rev-parse HEAD", ws).stdout.strip()
        probe = ("import sys; sys.path.insert(0, '.claude/scripts'); from jflowlib.repo import Repo; "
                 "from jflowlib.workflow import verdict_staleness as v; print(repr(v(Repo('.'), sys.argv[1])))")
        run = lambda text: sh([sys.executable, "-c", probe, text], ws, {"TMPDIR": t}).stdout.strip()
        check(run(f"**Verified at:** {head}") == "None", "a verdict at HEAD is reported stale")
        check("does not say" in run("**Verdict:** APPROVED"), "a verdict without «Verified at» is not flagged")
        (ws / "docs").mkdir(exist_ok=True)
        (ws / "docs" / "x.md").write_text("x", encoding="utf-8")
        sh("git add -A && git -c user.email=t@t -c user.name=t commit -q -m docs", ws)
        check(run(f"Verified at: {head}") == "None", "a docs-only commit after the verdict is reported stale")
        (ws / "app.py").write_text("x", encoding="utf-8")
        sh("git add -A && git -c user.email=t@t -c user.name=t commit -q -m code", ws)
        check("app.py" in run(f"Verified at: {head}"), "a code commit after the verdict is not flagged")


def probe(ws, code, *args):
    """Run a snippet of jflowlib inside the throwaway repository (its own working folder)."""
    pre = "import sys; sys.path.insert(0, '.claude/scripts'); from jflowlib.repo import Repo; repo = Repo('.'); "
    return sh([sys.executable, "-c", pre + code, *args], ws, {"TMPDIR": str(ws.parent / f"tmp-{ws.name}")}).stdout.strip()


def commit(ws, msg, allow_empty=True):
    sh(f"git add -A && git -c user.email=t@t -c user.name=t commit -q {'--allow-empty ' if allow_empty else ''}-m '{msg}'", ws)


@test
def scripts_multi_id_commits():
    """A commit that names several requirements counts for each: release and the built check see #673."""
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        sh("git branch -m dev && git branch main", ws)
        commit(ws, "fix(api): the port of the e2e base (#672, #673)")
        commit(ws, "feat: one more (#626)")
        out = probe(ws, "from jflowlib.workflow import pending_release_ids as p; from jflowlib.spec import "
                        "merged_in_integration as m; print(p(repo), m(repo, 673), m(repo, 67))")
        check(out == "[626, 672, 673] True False" or out == "[672, 673, 626] True False", f"got {out}")


@test
def scripts_evidence_reports():
    """evidence needs the requirement id, and leaves out JUnit reports written before the branch started."""
    import time
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        sh("git branch -m dev", ws)
        commit(ws, "base")
        time.sleep(1.1)
        jflow(ws, "branch", "5", "x")
        r = jflow(ws, "evidence", "--ids", "ACC-01", ok=(2,))
        check("required" in r.stderr, f"evidence without an id was accepted:\n{r.stderr}")
        junit = ws / "reports" / "junit"
        junit.mkdir(parents=True)
        (junit / "old.xml").write_text('<testsuite><testcase name="[ACC-02] old"><failure message="x"/></testcase>'
                                       '</testsuite>', encoding="utf-8")
        os.utime(junit / "old.xml", (time.time() - 86400, time.time() - 86400))
        (junit / "new.xml").write_text('<testsuite><testcase name="[ACC-01] logs in"/></testsuite>', encoding="utf-8")
        r = jflow(ws, "evidence", "5", "--ids", "ACC-01", "--dry")
        check("Left out" in r.stdout and "old.xml" in r.stdout and "0 fail" in r.stdout, f"stale report counted:\n{r.stdout}")
        r = jflow(ws, "evidence", "5", "--id", "ACC-01", ok=(2,))
        check("unrecognized" in r.stderr, "--id was taken as an abbreviation of --ids")


@test
def scripts_spec_already_built():
    """spec check and push accept what the requirement itself already did (S4, S14), also when another one
    changed the row later, and still refuse what is not its own; S13 sees the new value of its own `add`."""
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        jflow(ws, "init-project", "--project-id", "1", "--instance", "dev", "--dry-run-jiku")
        jflow(ws, "def-base")
        sh("git branch -m dev", ws)
        prd = ws / "_jflow" / "prd"
        params, inv = prd / "parameters.md", prd / "domain" / "invariants.md"
        p0, i0 = params.read_text(encoding="utf-8").rstrip(), inv.read_text(encoding="utf-8") + "\n"

        def last_row(text):
            return [l for l in text.splitlines() if l.startswith("|")][-1]

        def state(prows, irows, msg):
            params.write_text(p0 + "\n" + "".join(f"| {n} | {v} | — | {o} |\n" for n, v, o in prows), encoding="utf-8")
            width = len(last_row(i0).strip("|").split("|"))  # rows go in the invariants table, at its width
            table = "".join("| " + " | ".join([i, x] + ["—"] * (width - 3) + [o]) + " |\n" for i, x, o in irows)
            inv.write_text(i0.replace(last_row(i0) + "\n", last_row(i0) + "\n" + table, 1), encoding="utf-8")
            commit(ws, msg)

        def draft(prows, crit="| add | 792-AC-01 | x |"):
            code = ("import sys; from jflowlib import spec as S; sp = S.Spec(792, {'scope': '## Includes\\n\\n- a', "
                    "'technicalSolution': 'x\\n\\n## Parameters\\n\\n| Change | Parameter | Value | Variable |\\n"
                    "|---|---|---|---|\\n' + sys.argv[1], 'acceptanceCriteria': '| Change | ID | Criterion |\\n"
                    "|---|---|---|\\n' + sys.argv[2]}); "
                    "S.draft_path(repo, 792).write_text(S.render_draft(sp, repo.language), encoding='utf-8')")
            probe(ws, code, "\n".join(f"| {c} | {n} | {v} | — |" for c, n, v in prows), crit)

        def obs(prows, crit="| add | 792-AC-01 | x |"):
            draft(prows, crit)
            return jflow(ws, "spec", "check", "792", "--source", "draft", "--offline", ok=(0, 1)).stdout

        old, other = ("old cap", "5 MB", "initial"), ("their cap", "7 MB", "#813")
        rule = ("INV-90", "Files over 10 MB are refused", "initial")
        state([old], [rule, ("INV-93", "to remove", "initial")], "base")
        out = obs([("add", "Upload cap", "10 MB")])
        check("No observations" in out, f"a new parameter is refused:\n{out}")
        state([("upload cap", "10 MB", "#792"), other], [rule, ("INV-91", "mine", "#792"), ("INV-92", "theirs", "#813")],
              "feat: cap (#792)")
        out = obs([("add", "Upload cap", "10 MB"), ("remove", "Old cap", "5 MB")],
                  "| add | INV-91 | mine |\n| remove | INV-93 | to remove |")
        check("No observations" in out, f"what #792 already did is refused:\n{out}")
        fake = Path(t) / "bin"  # no Jiku here: the dry-run write is what shows that push went past the checks
        fake.mkdir()
        (fake / "jiku").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        (fake / "jiku").chmod(0o755)
        r = sh([sys.executable, ".claude/scripts/jflow.py", "spec", "push", "792", "--offline"], ws,
               {"TMPDIR": str(ws.parent / f"tmp-{ws.name}"),
                "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}"}, ok=None)
        check("requirements.792.edit" in r.stdout + r.stderr, f"spec push refuses what #792 already did:\n{r.stdout}")
        out = obs([("add", "Their cap", "7 MB"), ("remove", "Never was", "1")], "| add | INV-92 | theirs |")
        check(out.count("[S14]") == 2 and out.count("[S4]") == 1, f"what is not #792's is accepted:\n{out}")
        out = obs([("add", "Upload cap", "20 MB")])
        check("[S13]" in out and "INV-90" in out, f"the old value in INV-90 is not seen:\n{out}")
        state([("upload cap", "20 MB", "#813"), other], [("INV-91", "changed", "#813")], "feat: more (#813)")
        out = obs([("add", "Upload cap", "10 MB")], "| add | INV-91 | mine |")
        check("No observations" in out, f"what #813 changed later is refused to #792:\n{out}")
        out = obs([], "| remove | INV-90 | x |")
        check("[S4]" in out, f"a removal made by #813 is accepted as #792's:\n{out}")


@test
def scripts_contract_inline_responses():
    """def-check reads a response written on the line of its status code, or of its shared name."""
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        jflow(ws, "init-project", "--project-id", "1", "--instance", "dev", "--dry-run-jiku")
        jflow(ws, "def-base")
        api = ws / "_jflow" / "apis" / "api.openapi.yaml"
        api.parent.mkdir(parents=True, exist_ok=True)
        api.write_text(CONTRACT.format(origin="initial") + """\
        '401': { $ref: '#/components/responses/Block' }
        '402': { "$ref": "#/components/responses/Inline" }
        '403':
          $ref: '#/components/responses/Block'
        '404': { description: no, x-failure: ACC-E1 }
        '405': { description: no, x-failure: [ACC-E2, 'ACC-E3'] }
        '406': { description: no, "x-failure": "9-AC-01" }
        '409': { $ref: '#/components/responses/Missing' }
        '410': { $ref: '#/components/responses/Bare' }
        '500': { description: nothing }
components:
  responses:
    Block:
      description: no
      x-failure: ACC-E1
    Inline: { description: no, x-failure: ACC-E1 }
    Bare: { description: no }
""", encoding="utf-8")
        out = jflow(ws, "def-check", ok=(0, 1)).stdout
        a4 = [l for l in out.splitlines() if "[A4]" in l]
        check(len(a4) == 3, f"expected 3 A4 observations (409, 500, Bare):\n{out}")
        check("the 409 response points to components.responses.Missing, which does not exist" in out, out)
        check("the 500 response has no x-failure" in out, out)
        check("components.responses.Bare: it has no x-failure" in out, out)
        got = probe(ws, "from jflowlib.definition import parse_contract as p; "
                        "print(p('_jflow/apis/api.openapi.yaml')[-1]['failures'])")
        for x in ("'ACC-E1'", "'ACC-E2'", "'ACC-E3'", "'9-AC-01'"):
            check(x in got, f"{x} is not among the failures of the operation: {got}")


@test
def scripts_contract_refs_and_affects():
    """def-check follows $ref to shared responses and refuses x-error-NNN keys; spec check refuses an
    Affects that is a local criterion (S20); mr-text never overwrites a hand-written MR text."""
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        jflow(ws, "init-project", "--project-id", "1", "--instance", "dev", "--dry-run-jiku")
        jflow(ws, "def-base")
        api = ws / "_jflow" / "apis" / "api.openapi.yaml"
        api.parent.mkdir(parents=True, exist_ok=True)
        body = (CONTRACT.format(origin="initial") + "        '403':\n          $ref: '#/components/responses/Forbidden'\n"
                "components:\n  responses:\n    Forbidden:\n      description: no\n      x-failure: [ACC-01]\n")
        api.write_text(body, encoding="utf-8")
        out = jflow(ws, "def-check", ok=(0, 1)).stdout
        check("403 response" not in out, f"a $ref to a shared response with x-failure is reported:\n{out}")
        api.write_text(body.replace("        '403':\n          $ref: '#/components/responses/Forbidden'\n",
                                    "        x-error-403:\n          description: no\n"), encoding="utf-8")
        out = jflow(ws, "def-check", ok=(0, 1)).stdout
        check("x-error-403" in out, f"the x-error-NNN trick is accepted:\n{out}")
        code = ("from jflowlib.definition import Definition; from jflowlib import spec as S; "
                "sp = S.Spec(9, {'scope': '## Includes\\n\\n- a', 'technicalSolution': '## Decisions\\n\\n"
                "| Type | ID | Topic | Decision | Rejected | Reason | Affects |\\n|---|---|---|---|---|---|---|\\n"
                "| new | DEC-90 | t | d | r | why | 9-AC-01 |', 'acceptanceCriteria': '| Change | ID | Criterion |\\n"
                "|---|---|---|\\n| add | 9-AC-01 | x |'}); "
                "print([o for o in S.check(sp, Definition(repo), {}) if 'S20' in o])")
        check("S20" in probe(ws, code), "an Affects naming a local criterion is not S20")
        mr = Path(probe(ws, "print(repo.tmp)")) / "mr-9.md"
        mr.write_text("hand-written", encoding="utf-8")
        code = ("from jflowlib import spec as S, workflow as W; sp = S.Spec(9, {'scope': 'x'}); "
                "W.mr_text(repo, sp, 'feat/9-x')")
        r = sh([sys.executable, "-c", "import sys; sys.path.insert(0, '.claude/scripts'); from jflowlib.repo import "
                "Repo; repo = Repo('.'); " + code], ws, {"TMPDIR": str(ws.parent / f"tmp-{ws.name}")}, ok=None)
        check(r.returncode != 0 and mr.read_text() == "hand-written", "mr-text overwrote a hand-written MR text")


@test
def scripts_similar_open():
    """out-of-scope finds an open requirement that looks like what it is about to create."""
    from jflowlib.jiku import similar_open
    rows = [{"id": 667, "title": "Visto en #627: test intermitente al registrar horas trabajadas", "state": "analisis"},
            {"id": 669, "title": "La lista de requisitos desborda en el móvil", "state": "analisis"},
            {"id": 600, "title": "Test intermitente de horas trabajadas", "state": "resuelto"}]
    near = similar_open("Visto en #636: test intermitente de horas trabajadas", rows)
    check([r["id"] for r, _ in near] == [667], f"similar: {near}")


@test
def scripts_jiku_list_table():
    """`jiku list --type incidencia --detail`: only that type, newest first, a one-line summary."""
    from jflowlib.jiku import list_table
    rows = [{"id": 7, "title": "A | b", "type": "incidencia", "state": "analisis", "priority": "alta",
             "createdAt": "2026-11-02T10:00:00Z",
             "description": "Origen: #3\n\n**El botón** no guarda. Pasa siempre; ver [log](https://x.io/1)."},
            {"id": 9, "title": "Feature", "type": "funcionalidad", "state": "analisis"},
            {"id": 12, "title": "Otra", "type": "incidencia", "state": "en_cola", "description": ""}]
    head, out = list_table(rows, "incidencia", detail=True)
    check(head[2] == "Summary" and [r[0] for r in out] == [12, 7], f"rows: {out}")
    check(out[1][1] == "A / b" and out[1][2] == "El botón no guarda." and out[1][4] == "2026-11-02",
          f"detail row: {out[1]}")
    check(out[0][2] == "—" and out[0][3] == "—", f"empty row: {out[0]}")
    check(len(list_table(rows)[1]) == 3, "without a type every row stays")


COMPOSE = """services:
  db:
    image: postgres:16
    ports:
      - "5432:5432"
    healthcheck:
      test: ["CMD", "pg_isready"]
  api:
    build: services/api
    ports:
      - "${API_PORT:-3000}:3000"
  fake-issuer:
    image: x
    profiles: [test]
"""


@test
def scripts_compose_conformance():
    """conformance reads Compose: services without a healthcheck, fixed host ports, make up without --wait."""
    from jflowlib.conformance import compose_services
    svcs = compose_services(COMPOSE)
    check(svcs["db"]["healthcheck"] and not svcs["api"]["healthcheck"], f"healthchecks: {svcs}")
    check(svcs["db"]["ports"] == ["5432:5432"] and svcs["api"]["ports"] == ["${API_PORT:-3000}:3000"], f"ports: {svcs}")
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        (ws / "docker-compose.yml").write_text(COMPOSE, encoding="utf-8")
        (ws / "Makefile").write_text("up:\n\tdocker compose up -d\n", encoding="utf-8")
        out = jflow(ws, "conformance").stdout
        check("without one: api, fake-issuer" in out, f"healthcheck row:\n{out}")
        check("fixed: db (5432:5432)" in out, f"ports row:\n{out}")
        check("does not use `docker compose up --wait`" in out, f"wait row:\n{out}")


@test
def scripts_clean_clone_and_moved_paths():
    """clean-clone has only what git has and names the ignored files; moved-paths finds old paths left."""
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        sh("git branch -m dev", ws)
        (ws / ".gitignore").write_text("*.sql\n", encoding="utf-8")
        (ws / "db").mkdir()
        (ws / "db" / "schema.sql").write_text("create table x();\n", encoding="utf-8")
        (ws / "apps" / "api").mkdir(parents=True)
        (ws / "apps" / "api" / "main.ts").write_text("export {}\n", encoding="utf-8")
        (ws / "README.md").write_text("Run `cd apps/api && npm start`. The API answers at /apps/api/ too.\n",
                                      encoding="utf-8")
        commit(ws, "base")
        r = jflow(ws, "clean-clone")
        dest = Path(re.search(r": (/\S+)", r.stdout).group(1))
        check(not (dest / "db" / "schema.sql").exists() and (dest / "README.md").exists(), "the clone is not clean")
        check("db/" in r.stdout, f"the ignored file is not named:\n{r.stdout}")
        jflow(ws, "branch", "3", "move")
        sh("mkdir -p services && git mv apps/api services/api", ws)
        commit(ws, "move")
        r = jflow(ws, "moved-paths", ok=(1,))
        check("apps/api/ → services/api/" in r.stdout and "README.md:1" in r.stdout, f"old path not found:\n{r.stdout}")
        (ws / "README.md").write_text("Run `cd services/api && npm start`. The API answers at /apps/api/ too.\n",
                                      encoding="utf-8")
        commit(ws, "fix readme")
        r = jflow(ws, "moved-paths")
        check("no reference to an old path is left" in r.stdout, f"a URL path was taken as an old path:\n{r.stdout}")


@test
def scripts_deploy_notes():
    """R5 reminds the note for whoever deploys; the release carries «Notas para instalaciones existentes»;
    mr-text puts «Before merging» first."""
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero", language="es")
        jflow(ws, "init-project", "--project-id", "1", "--instance", "dev", "--dry-run-jiku", "--language", "es")
        jflow(ws, "def-base")
        (ws / ".env.example").write_text("A=1\n", encoding="utf-8")
        (ws / "CHANGELOG.md").write_text("# Changelog\n\n## [Sin publicar]\n", encoding="utf-8")
        sh("git branch -m dev", ws)
        commit(ws, "base")
        jflow(ws, "branch", "8", "tz")
        (ws / ".env.example").write_text("A=1\nJIKU_TIME_ZONE=America/Argentina/Buenos_Aires\n", encoding="utf-8")
        commit(ws, "feat: team time zone (#8)")
        out = jflow(ws, "def-check", "--requirement", "8", ok=(0, 1)).stdout
        check("[R5]" in out and "JIKU_TIME_ZONE" in out, f"no R5 reminder:\n{out}")
        (ws / "CHANGELOG.md").write_text("# Changelog\n\n## [Sin publicar]\n\n### Notas para instalaciones existentes\n\n"
                                         "- Definir `JIKU_TIME_ZONE` (#8)\n", encoding="utf-8")
        out = jflow(ws, "def-check", "--requirement", "8", ok=(0, 1)).stdout
        check("[R5]" not in out, f"R5 with the note written:\n{out}")
        sec = probe(ws, "from jflowlib import workflow as W; print(W.changelog(repo, '1.1.0', "
                        "[{'id': 8, 'title': 'Zona horaria', 'type': 'funcionalidad'}], write=False))")
        check("### Notas para instalaciones existentes" in sec and "JIKU_TIME_ZONE" in sec, f"release section:\n{sec}")
        tmp = Path(probe(ws, "print(repo.tmp)"))
        (tmp / "before-merge-8.md").write_text("- Publish the callout image 1.1.0 (other repository)\n", encoding="utf-8")
        text = probe(ws, "from jflowlib import spec as S, workflow as W; print(W.mr_text(repo, S.Spec(8, {'scope': 'x'}), "
                         "'feat/8-tz')[1])")
        check(text.index("### Before merging") < text.index("### Evidence"), f"Before merging is not first:\n{text}")


@test
def scripts_draft_values_and_clean_clones():
    """The draft lists the allowed values in the product language; only one clean clone is ever kept,
    and run-end removes it."""
    from jflowlib import spec as S
    es = S.render_draft(S.Spec(1, S.empty("es")), "es")
    check("agrega | modifica | elimina" in es and "nueva | revierte | respeta" in es, f"es draft:\n{es[:400]}")
    check(S.parse_draft(es, 1).fields == S.Spec(1, S.empty("es")).fields, "the values comment leaks into a field")
    with tempfile.TemporaryDirectory() as t:
        ws = product(Path(t), "turnero")
        commit(ws, "base")
        jflow(ws, "clean-clone")
        commit(ws, "more")
        jflow(ws, "clean-clone")
        tmp = Path(probe(ws, "print(repo.tmp)"))
        check(len(list(tmp.glob("clean-*"))) == 1, "more than one clean clone kept")
        jflow(ws, "run-start", "4", ok=(0, 1))
        jflow(ws, "run-end", "4", ok=(0, 1))
        check(not list(tmp.glob("clean-*")), "run-end did not remove the clean clone")


@test
def scripts_lang():
    """lang tells the skill the product language before any user text, and that templates are not copied."""
    with tempfile.TemporaryDirectory() as t:
        out = jflow(product(Path(t) / "es", "turnero", language="es"), "lang").stdout
        check("Product language: es (Spanish)" in out and "never copied" in out, f"es:\n{out}")
        out = jflow(product(Path(t) / "en", "turnero", language="en"), "lang").stdout
        check("in English" in out, f"en:\n{out}")
        out = jflow(product(Path(t) / "none", "turnero"), "lang").stdout
        check("No project yet" in out, f"no project:\n{out}")


@test
def scripts_spec_review():
    """spec review summarizes a draft by ID and lists the decisions taken by best practice."""
    from jflowlib import spec as S
    sp = S.Spec(9, {
        "scope": "## Includes\n\n- Cerrar sesión también en el proveedor\n\n## Excludes\n\n- Revocar el token (#12)\n",
        "technicalSolution": "Resumen\n\n## Parameters\n\n| Change | Parameter | Value | Variable |\n|---|---|---|---|\n"
                             "| add | Intervalo | 30 s | KEYS_INTERVAL |\n\n## Decisions\n\n"
                             "| Type | ID | Topic | Decision | Rejected | Reason | Affects |\n|---|---|---|---|---|---|---|\n"
                             "| new | DEC-40 | Logout | POST al proveedor | GET | Lo pide OIDC (propuesto) | ACC-13 |\n"
                             "| new | DEC-41 | Alcance | Los cuatro botones | Solo el gestor | Lo dijo el usuario | ACC-13 |\n",
        "acceptanceCriteria": "| Change | ID | Criterion |\n|---|---|---|\n| add | ACC-20 | a |\n| modify | ACC-13 | b |\n"})
    text = S.review(sp, "/tmp/spec-9.md")
    check("add ACC-20; modify ACC-13; remove none" in text, f"criteria line wrong:\n{text}")
    check("DEC-40: POST al proveedor" in text and "DEC-41: Los" not in text, f"best-practice list wrong:\n{text}")
    check("Revocar el token (#12)" in text and "Intervalo (add)" in text, f"left out / parameters wrong:\n{text}")


@test
def scripts_visual_pairs_html():
    """visual-pairs renders an HTML reference (or reuses an up-to-date render), and reports a reference
    it cannot render or a file that is not an image instead of crashing."""
    try:
        from PIL import Image
    except ImportError:
        print("    (skipped: no PIL)")
        return
    import time
    from types import SimpleNamespace
    from jflowlib import render as R
    from jflowlib import spec as S
    from jflowlib import visual as V
    sp = S.Spec(7, {"technicalSolution": "Resumen\n\n## Technical detail\n\n### Visual reference\n"
                    "Package: `design`\n\n| Screen | Reference | Route | State |\n|---|---|---|---|\n"
                    "| img | img.png | /a | x |\n| page | page.html | /b | x |\n| broken | img.png | /c | x |\n"})
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        design, shots = root / "design", root / "reports" / "screenshots" / "7"
        design.mkdir()
        shots.mkdir(parents=True)
        Image.new("RGB", (400, 300), "red").save(design / "img.png")
        (design / "page.html").write_text('<body style="margin:0"><div style="height:1500px;background:blue">'
                                          'x</div></body>', encoding="utf-8")
        for name in ("img", "page"):
            Image.new("RGB", (800, 1200), "white").save(shots / f"{name}.png")
        (shots / "broken.png").write_text("not an image", encoding="utf-8")
        repo = SimpleNamespace(root=root)

        def run(chrome):
            old = os.environ.get("JFLOW_CHROME")
            if chrome is None:
                os.environ.pop("JFLOW_CHROME", None)
            else:
                os.environ["JFLOW_CHROME"] = chrome
            try:
                return {r[0]: r for r in V.pairs(repo, sp)}
            finally:
                os.environ.pop("JFLOW_CHROME", None)
                if old is not None:
                    os.environ["JFLOW_CHROME"] = old

        rows = run(str(root / "no-chrome"))
        check(not rows["img"][5] and rows["img"][3].is_file(), f"image pair failed: {rows['img']}")
        check("no Chromium" in rows["page"][5], f"missing browser not reported: {rows['page']}")
        check("not an image" in rows["broken"][5], f"bad screenshot not reported: {rows['broken']}")

        render = shots / "references" / "page.png"
        render.parent.mkdir()
        Image.new("RGB", (800, 900), "green").save(render)
        rows = run(str(root / "no-chrome"))
        check(not rows["page"][5], f"an up-to-date render was not reused: {rows['page']}")
        os.utime(design / "page.html", (time.time() + 5, time.time() + 5))
        rows = run(str(root / "no-chrome"))
        check("no Chromium" in rows["page"][5], "a render older than the package was reused")

        if R.find_chrome() is None:
            print("    (no Chromium here: the real render is not tried)")
            return
        rows = run(None)
        check(not rows["page"][5], f"the HTML reference was not rendered: {rows['page']}")
        with Image.open(render) as im:
            check(im.size == (800, 1500), f"render is not the whole page at the screenshot's width: {im.size}")
            check(im.getpixel((10, 1400))[2] > 200, "render does not show the page")


@test
def scripts_e2e_matrix():
    """e2e-matrix crosses criteria with the touched entries and the actors of their rows, finds the test
    that carries both tags, and takes the reasons of e2e-{id}.md (lists and globs)."""
    with tempfile.TemporaryDirectory() as t:
        ws = git_repo(Path(t) / "p")
        shutil.copytree(CLAUDE, ws / ".claude", ignore=shutil.ignore_patterns("__pycache__"))
        (ws / ".gitignore").write_text(".claude/\n", encoding="utf-8")
        prd = ws / "_jflow" / "prd"
        (prd / "blocks").mkdir(parents=True)
        (prd / "architecture").mkdir()
        (prd / "blocks" / "HOR.md").write_text(
            "---\nprefix: HOR\n---\n# Horas\n\n## Requirements\n\n| ID | Requirement | Actor | Origin |\n|---|---|---|---|\n"
            "| HOR-01 | Edita su carga | U-01, U-02 | #5 |\n| HOR-02 | Tope diario | — | #5 |\n\n"
            "## Failure conditions\n\n| ID | Condition | Result | Origin |\n|---|---|---|---|\n"
            "| HOR-E1 | Edita la de otro | 403 | #5 |\n| HOR-E2 | Falta la fecha | 400 | #5 |\n", encoding="utf-8")
        (prd / "architecture" / "services.md").write_text(
            "# Services\n\n## Services\n\n| Service | Type | Exposes | Folder | Origin |\n|---|---|---|---|---|\n"
            "| api | service | HTTP | services/api | initial |\n| web | frontend | — | services/web | initial |\n"
            "| docs | service | HTTP | services/docs | initial |\n", encoding="utf-8")
        (prd / "architecture" / "testing.md").write_text(
            "# Testing\n\n## Entry points\n\n| Entry point | Type | Service | Actors | How it is tested | Test | Origin |\n"
            "|---|---|---|---|---|---|---|\n"
            "| Gestor | web | web | U-01, U-02 | browser | `services/web/e2e` | initial |\n"
            "| api HTTP | HTTP | api | U-01, U-02, U-03 | token | `services/api/e2e/api.e2e.ts` | initial |\n"
            "| Público | web | api | U-05 | anonymous | `services/api/e2e/public.e2e.ts` | initial |\n",
            encoding="utf-8")
        for f in ("services/web/e2e/edit.e2e.ts", "services/api/e2e/api.e2e.ts", "services/docs/x.ts"):
            (ws / f).parent.mkdir(parents=True, exist_ok=True)
            (ws / f).write_text("// base\n", encoding="utf-8")
        commit(ws, "base")
        sh("git branch -m dev && git switch -q -c feat/5-x", ws)
        (ws / "services/web/e2e/edit.e2e.ts").write_text(
            "test('[HOR-01][U-02] edits her load', () => {});\ntest('[HOR-E1] refused', () => {});\n", encoding="utf-8")
        (ws / "services/api/e2e/api.e2e.ts").write_text(
            "test('[HOR-01][U-01][U-02] edits over HTTP', () => {});\n", encoding="utf-8")
        ids = "HOR-01,HOR-02,HOR-E1,HOR-E2,INV-01"
        r = jflow(ws, "e2e-matrix", "5", "--ids", ids, ok=(1,))
        out = r.stdout
        check("Touched entries: Gestor, api HTTP" in out and "Público" not in out,
              f"entries wrong (an entry with none of the actors counts, or docs was taken):\n{out}")
        check(re.search(r"ok\s+HOR-01 · Gestor · U-02", out) and re.search(r"MISSING HOR-01 · Gestor · U-01", out),
              f"actor cells wrong:\n{out}")
        check(re.search(r"ok\s+HOR-01 · api HTTP · U-01", out) and "HOR-01 · api HTTP · U-03" not in out,
              f"an actor of the entry but not of the row got a cell:\n{out}")
        check(re.search(r"ok\s+HOR-E1 · Gestor:", out) and re.search(r"MISSING HOR-E1 · api HTTP", out),
              f"failure cells wrong:\n{out}")
        check(re.search(r"MISSING HOR-02 · Gestor", out), f"a row with no actor has no cells:\n{out}")
        check("outside INV-01" in out, f"an ID outside the blocks was not reported:\n{out}")
        workdir = Path(jflow(ws, "workdir").stdout.strip())
        workdir.mkdir(parents=True, exist_ok=True)
        (workdir / "e2e-5.md").write_text(
            "- HOR-E* | api HTTP | * | the api refuses it before core, proven by its integration test\n"
            "- HOR-02, HOR-E2 | Gestor | - | server rule, the screen only shows the message\n"
            "- HOR-01 | Gestor | U-01 | an admin edits from the api only\n", encoding="utf-8")
        r = jflow(ws, "e2e-matrix", "5", "--ids", ids, ok=(1,))
        out = r.stdout
        check(re.search(r"n/a\s+HOR-E1 · api HTTP: the api refuses", out) and re.search(r"n/a\s+HOR-E2 · Gestor", out)
              and re.search(r"n/a\s+HOR-01 · Gestor · U-01", out), f"reasons not taken:\n{out}")
        check(re.search(r"MISSING HOR-02 · api HTTP", out) , f"a cell was wrongly excused:\n{out}")
        (workdir / "e2e-5.md").write_text((workdir / "e2e-5.md").read_text(encoding="utf-8")
                                          + "- HOR-02 | api HTTP | - | proven by the integration test\n", encoding="utf-8")
        r = jflow(ws, "e2e-matrix", "5", "--ids", ids)
        check("MISSING" not in r.stdout and "10/10 cells" in r.stdout, f"complete matrix not accepted:\n{r.stdout}")


# ---------- install and update ----------

def remote(tmp, version, change=None):
    """A git repository standing for github.com/gravadigital/jiku-flow, at a tagged version."""
    r = tmp / "remote"
    if not r.exists():
        git_repo(r)
        shutil.copytree(CLAUDE, r / ".claude", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "install.sh", r / "install.sh")
    if change:
        change(r)
    (r / ".claude" / "VERSION").write_text(version + "\n")
    sh(f"git add -A && git -c user.email=t@t -c user.name=t commit -q -m v{version} && git tag v{version}", r)
    return r


def install(repo, rem, *args):
    return sh(["bash", str(rem / "install.sh"), "--repo", str(rem), *args], repo)


@test
def install_into_empty_repo():
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        rem = remote(t, "1.0.0")
        p = git_repo(t / "p")
        install(p, rem)
        c = p / ".claude"
        check((c / "scripts" / "jflow.py").exists() and (c / ".jflow-manifest").exists(), "not installed")
        check((c / ".jflow-version").read_text().strip() == "1.0.0", ".jflow-version")
        check("jiku flow: begin" in (c / "CLAUDE.md").read_text(), "CLAUDE.md block")
        r = install(p, rem) if False else sh(["bash", str(rem / "install.sh"), "--repo", str(rem)], p, ok=None)
        check(r.returncode != 0 and "already installed" in r.stderr, "a second install is not refused")


@test
def install_keeps_the_users_claude():
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        rem = remote(t, "1.0.0")
        p = git_repo(t / "p")
        c = p / ".claude"
        (c / "skills" / "mine").mkdir(parents=True)
        (c / "skills" / "mine" / "SKILL.md").write_text("mine\n")
        (c / "settings.json").write_text(json.dumps({
            "permissions": {"allow": ["Bash(npm:*)"]}, "model": "opus",
            "hooks": {"Stop": [{"matcher": "", "hooks": [{"type": "command", "command": "echo hi"}]}]}}))
        (c / "CLAUDE.md").write_text("# Mine\n\nBe nice.\n")
        out = install(p, rem)
        out = out.stdout if hasattr(out, "stdout") else str(out)
        check("Not jiku flow" in out and "skills/: mine" in out and "echo hi" in out,
              f"the installer does not list what is not jiku flow:\n{out[-1500:]}")
        s = json.loads((c / "settings.json").read_text())
        check(s.get("model") == "opus" and "Bash(npm:*)" in s["permissions"]["allow"], "user settings lost")
        check(any(h["command"] == "echo hi" for e in s["hooks"]["Stop"] for h in e["hooks"]), "user hook lost")
        check(any("jflow-pre-compact" in h["command"] for e in s["hooks"]["PreCompact"] for h in e["hooks"]),
              "jiku flow hook missing")
        check((c / "skills" / "mine" / "SKILL.md").read_text() == "mine\n", "user skill touched")
        md = (c / "CLAUDE.md").read_text()
        check(md.startswith("# Mine") and "jiku flow: begin" in md, "CLAUDE.md not merged")


@test
def update_respects_local_changes():
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        rem = remote(t, "1.0.0")
        p = git_repo(t / "p")
        install(p, rem)
        c = p / ".claude"
        with open(c / "specs" / "jiku.md", "a") as f:
            f.write("local\n")
        with open(c / "skills" / "jflow-spec" / "SKILL.md", "a") as f:
            f.write("local\n")

        def v11(r):
            with open(r / ".claude" / "skills" / "jflow-status" / "SKILL.md", "a") as f:
                f.write("new in 1.1\n")
            (r / ".claude" / "specs" / "functional-analysis.md").unlink()
            s = json.loads((r / ".claude" / "settings.json").read_text())
            s["permissions"]["allow"] = [a for a in s["permissions"]["allow"] if a != "WebSearch"] + ["Bash(docker:*)"]
            (r / ".claude" / "settings.json").write_text(json.dumps(s, indent=2))
            # a longer framework-update.sh: `update` overwrites the script that is running
            fu = r / ".claude" / "scripts" / "framework-update.sh"
            lines = fu.read_text().split("\n")
            fu.write_text("\n".join(lines[:1] + ["# padding line"] * 40 + lines[1:]))
        remote(t, "1.1.0", v11)
        env = {"JFLOW_REPO_URL": str(rem), "TMPDIR": str(t / "tmp")}
        (t / "tmp").mkdir()
        u = ".claude/scripts/framework-update.sh"
        sh(f"bash {u} fetch-remote", p, env)
        d = sh(f"bash {u} detect-changes", p, env).stdout
        check("MODIFIED: 2" in d and "REMOVE: 1" in d, f"detect-changes:\n{d}")
        sh("git -c user.email=t@t -c user.name=t commit -q --allow-empty -m base", p)
        check("CLAUDE_DIRTY" in sh(f"bash {u} check-clean", p, env).stdout, "check-clean missed the local changes")
        r = sh(f"bash {u} update --keep specs/jiku.md", p, env, ok=None)
        check(r.returncode == 0, f"update failed when it overwrote its own script:\n{r.stderr[-600:]}")
        sh(f"bash {u} migrate", p, env)
        v = sh(f"bash {u} verify", p, env).stdout
        check("installation verified" in v, f"verify-install did not pass:\n{v}")
        sh(f"bash {u} cleanup", p, env)
        v = sh(f"bash {u} verify", p, env, ok=None)
        check(v.returncode == 0 and "Verified with" not in v.stdout, f"verify after cleanup:\n{v.stdout}")
        sh(f"bash {u} commit 1.0.0", p, dict(env, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                                               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))
        log = sh("git log -1 --format=%s%n%b", p).stdout
        check("chore: update jiku flow to 1.1.0" in log and "From 1.0.0." in log, f"commit:\n{log}")
        check(not sh("git status --porcelain -- .claude", p).stdout.strip(), ".claude/ left uncommitted")
        check((c / ".jflow-version").read_text().strip() == "1.1.0", ".jflow-version not moved")
        check("new in 1.1" in (c / "skills" / "jflow-status" / "SKILL.md").read_text(), "not updated")
        check(not (c / "specs" / "functional-analysis.md").exists(), "dropped file not removed")
        check((c / "specs" / "jiku.md.new").exists() and "local" in (c / "specs" / "jiku.md").read_text(),
              "--keep not honoured")
        check((c / "skills" / "jflow-spec" / "SKILL.md.bkp").exists(), "replaced file has no .bkp")
        allow = json.loads((c / "settings.json").read_text())["permissions"]["allow"]
        check("Bash(docker:*)" in allow and "WebSearch" not in allow, f"settings not merged: {allow}")


# ---------- runner ----------

def main(argv):
    only = argv[0] if argv else ""
    chosen = [t for t in TESTS if only in t.__name__]
    failed = 0
    for t in chosen:
        try:
            t()
            print(f"ok    {t.__name__}")
        except Fail as e:
            failed += 1
            print(f"FAIL  {t.__name__}: {e}")
        except Exception:
            failed += 1
            print(f"ERROR {t.__name__}\n{traceback.format_exc()}")
    print(f"\n{len(chosen) - failed}/{len(chosen)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
