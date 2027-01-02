#!/usr/bin/env python3
"""What tools/release.sh --dry-run takes for tested, and how it tests the rest. It may leave out what GitHub has tested (.github/workflows/test.yml) only
after three whole runs of this very commit, each with other random numbers, with enough installations, and with the same files. What needs files of the maker's
it tests here, or says that it has not. And what tools/release.sh alone takes for tested then, before it pushes the tag. Here it runs in a small repository
where whatever builds or tests only writes down how it was called, and a program in the place of gh knows runs of every other kind, too."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
NEEDED = "bash cat cmp cp dirname env find git grep head mkdir mktemp rm sha256sum sort tar tr".split()  # nothing else is there, above all not the real gh
EVERY = ["ORIGINAL", "BOOTRECORD", "RECORD", "PARTS"]  # the maker's files, and which of them some tests need
THEIRS = {"flash kinds": {"PARTS"}, "boot update writer nand fast store mend remedy": {"ORIGINAL", "BOOTRECORD"}, "net": {"ORIGINAL", "RECORD"}}
WITH = "PATH HOME USER LANG TMPDIR PYTHON QEMU CPUS JOBS TESTS ORIGINAL BOOTRECORD RECORD PARTS".split()  # what the tests get of what was set
LEFT = {n: "1" for n in "ONLY SOME SEED SEEDS RUNS CASES MANY FULL NOISE ROUNDS LOGS OWN PAGES WRITE NOPART BUILTIN KEYS".split()}  # from other work
PACK = '''#!/bin/bash
mkdir -p "$1/nocturne-1.0.0/os" && cp os/a02os.bin "$1/nocturne-1.0.0/os/" && cd "$1"
echo package >nocturne-1.0.0.tar.gz && echo update >Nocturne-1.0.0.nocturne && sha256sum nocturne-1.0.0.tar.gz Nocturne-1.0.0.nocturne >SHA256SUMS
'''
CALLED = '''#!/bin/bash
cd "$(dirname "$0")/.." && echo "{0}$*|$(env | grep -o '^[A-Z_]*=.*' | grep -vE '^(PWD|OLDPWD|SHLVL|_)=' | sort | tr '\\n' ' ')" >>"{1}"
[[ $* != *mkupdate* ]] || echo update >tested.nocturne
[ -z "${{LOGS-}}" ] || {{ mkdir -p "$LOGS" && echo "{2}" >"$LOGS/summary"; }}
'''
# tools/container.sh has none, as only this script needs it, and that runs outside
CMP = '''
import sys
from pathlib import Path
one, other = (Path(name).read_bytes() for name in sys.argv[1:] if name != "-s")
sys.exit(one != other)
'''
# It answers what the script asks, and nothing else: whoever asks in another way has to teach it that
GH = '''
import json, re, sys
from pathlib import Path
here, ask = Path(__file__).parent, sys.argv[1:]
said = lambda name: ask[ask.index(name) + 1]
commit, sums, runs = json.loads((here / "runs").read_text())
if runs is None:
    sys.exit("To get started with GitHub CLI, please run:  gh auth login")
if ask[:2] == ["run", "list"]:
    attempt = re.fullmatch(r"\\.\\[\\] \\| select\\(\\.attempt == (\\d+)\\)\\.databaseId", said("--jq"))[1]
    for n, r in enumerate(runs):
        if (r["workflow"], r.get("commit", commit), r["ended"], str(r["attempt"])) == (said("--workflow"), said("--commit"), said("--status"), attempt):
            print(n)
elif ask[:2] == ["run", "download"] and said("--name") == "nocturne" and runs[int(ask[2])]["how"]:
    (Path(said("--dir")) / "SHA256SUMS").write_text(runs[int(ask[2])].get("sums", sums))
    (Path(said("--dir")) / "how").write_text(runs[int(ask[2])]["how"])
else:
    sys.exit("no valid artifacts found to download")
'''


def run(seed, **other):
    return dict(workflow="test.yml", ended="success", attempt=1, how=f"{seed} 24\n") | other


TWO = [run(2), run(3)]
CASES = {  # has GitHub tested it?
    "three whole runs": (True, [*TWO, run(4)]),
    "three, and what every push starts": (True, [run(1, how="1 6\n"), *TWO, run(4), run(5, ended="failure")]),
    "two": (False, TWO),
    "none": (False, []),
    "three, but two with the same numbers": (False, [*TWO, run(3)]),
    "one is of another commit": (False, [*TWO, run(4, commit="d1" * 20)]),
    "one is no run of the tests": (False, [*TWO, run(4, workflow="release.yml")]),
    "one has failed": (False, [*TWO, run(4, ended="failure")]),
    "one was cancelled": (False, [*TWO, run(4, ended="cancelled")]),
    "one is not through yet": (False, [*TWO, run(4, ended="")]),
    "one had failed in part, and only that part was started again": (False, [*TWO, run(4, attempt=2)]),
    "one has packed other files": (False, [*TWO, run(4, sums="01ab  nocturne-1.0.0.tar.gz\n")]),
    "one had fewer installations": (False, [*TWO, run(4, how="4 23\n")]),
    "the files of one are gone": (False, [*TWO, run(4, how="")]),
    "nobody is logged in": (False, None),
    "there is no gh": (False, 0),
}


def write(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def small(top, runs, summary="ok    nand"):
    """Such a repository. Returns release(words, the maker's files that are here): what was called, with what of the environment, what the script said, and what
    was wrong with that. summary: what the tests say that need these files"""
    here, commands, called, home = top / "here", top / "bin", top / "called", top / "home"
    for name, text in {"VERSION": "1.0.0", "CHANGELOG.md": "## 1.0.0", "os/news.txt": "1.0.0", "os/a02os.bin": "the system", ".gitignore": "/dist/"}.items():
        write(here / name, text + "\n")
    write(here / "tools/release.sh", (TOOLS / "release.sh").read_text(encoding="utf-8"), 0o755)
    write(here / "tools/pack.sh", PACK, 0o755)
    write(here / "tools/container.sh", CALLED.format("", called, "skip  nand: needs ORIGINAL and BOOTRECORD"), 0o755)
    write(here / "tools/test.sh", CALLED.format("outside: ", called, summary), 0o755)
    for name in EVERY:
        write(top / name / "original.lfi", "the maker's\n")
    for folder in (commands, home, top / "tmp"):
        folder.mkdir()
    for name in NEEDED:
        if shutil.which(name):
            (commands / name).symlink_to(shutil.which(name))
        elif name == "cmp":
            write(commands / name, f"#!{sys.executable}\n{CMP}", 0o755)
        else:
            sys.exit(f"FAIL  {name} is not there")
    env = {"PATH": str(commands), "HOME": str(home), "TMPDIR": str(top / "tmp"), "JOBS": "2", **LEFT}
    git = ["git", "-C", str(here)]
    for words in (["init", "-q", "-b", "main"], ["config", "user.name", "x"], ["config", "user.email", "x@example.com"], ["add", "."],
                  ["commit", "-qm", "All of it"], ["init", "-q", "--bare", str(top / "github")], ["remote", "add", "origin", str(top / "github")]):
        subprocess.run(git + words, check=True, env={"PATH": str(commands), "HOME": str(home)})
    if runs != 0:
        commit = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        subprocess.run([here / "tools/pack.sh", top / "theirs"], cwd=here, check=True, env=env)
        write(commands / "gh", f"#!{sys.executable}\n{GH}", 0o755)
        write(commands / "runs", json.dumps([commit, (top / "theirs/SHA256SUMS").read_text(), runs]))

    def release(words, maker):
        called.unlink(missing_ok=True)
        files = {name: str(top / name / ("original.lfi" if name != "PARTS" else "")) for name in maker}
        r = subprocess.run([here / "tools/release.sh", *words], capture_output=True, text=True, env=env | files)
        calls = [l.split("|") for l in called.read_text().splitlines()] if called.exists() else []
        well = not r.returncode and not [*(top / "tmp").iterdir()] and (not r.stderr or not words)  # git says something when it pushes
        return calls, r.stdout, "" if well else f"it ended with {r.returncode}: {r.stdout}{r.stderr}"
    return release


def not_tested(said):
    return "".join(re.findall(r"^Not tested.*: (.*)$", said, re.M))


def wrong(there, calls, said, failed, maker):
    """What is not as it should be: each test once, none of them with anything that was left over, and it is said which could not be"""
    own = [names for names, files in THEIRS.items() if files <= set(maker)]
    wanted = ["tools/test.sh" + " parts host" * there, "python3 tools/mkupdate.py -o tested.nocturne", "tools/check.sh", "python3 tools/test_install.py dist"]
    wanted += [f"outside: {' '.join(own)}"] * bool(own)
    found = [failed] * bool(failed)
    if [c.strip() for c, _ in calls] != wanted:
        found.append(f"called: {[c for c, _ in calls]} instead of {wanted}")
    if not_tested(said) != " ".join(names for names in THEIRS if names not in own):
        found.append(f"it says: {said}")
    for c, env in calls:
        had = dict(x.split("=", 1) for x in env.split())
        also = {"tools/test.sh": {"ROUNDS": "0" if there else "50", "LOGS": "logs"}, "outside:": {"LOGS": "logs/own"}}.get(c.split()[0], {})
        if "mkupdate" not in c and ({n: v for n, v in had.items() if n not in WITH} != also or had.get("JOBS") != "2"):
            found.append(f"{c} got {env}")
    return found


def only_here():
    """The tests that do more, or anything at all, with the maker's files: by what stands in tools/test.sh. And those that release.sh names"""
    script, tests = ((TOOLS / name).read_text(encoding="utf-8") for name in ("release.sh", "test.sh"))
    lines = [l for l in tests.splitlines() if re.search(r'\brun [\w$-]+ ("\$maker"|.*"\$\{(original|starts|whole)\[@\]\}")', l)]
    return {re.search(r"\brun (\w+)", l)[1] for l in lines}, set(" ".join(re.findall(r'^with "([^"]*)"', script, re.M)).split())


def after(top, before, now):
    """A dry run with these of the maker's files, and then the release itself with those: is anything wrong with that?"""
    release = small(top, [*TWO, run(4)])
    failed = release(["--dry-run"], before)[2]
    if failed:
        return [failed]
    calls, said, failed = release([], now)
    if set(now) <= set(before):  # what was tested counts, and what is not here now was here then
        found = [failed] * bool(failed) + [f"tested again: {calls}"] * bool(calls) + [f"it says: {said}"] * (bool(not_tested(said)) == (before == EVERY))
    else:
        found = wrong(True, calls, said, failed, now)
    tag = subprocess.run(["git", "-C", top / "github", "for-each-ref", "--format=%(contents)", "refs/tags/v1.0.0"], capture_output=True, text=True).stdout
    return found + ["there is no tag with the checksums"] * ((top / "here/dist/SHA256SUMS").read_text() not in tag)


def skipped(top):
    """The maker's files are here, and something else is missing that their tests need"""
    _, said, failed = small(top, CASES["three whole runs"][1], "skip  nand: needs the unicorn module for Python")(["--dry-run"], EVERY)
    return ["it takes that for tested"] * ("needs the unicorn module" not in said or not failed or (top / "here/dist/passed").exists())


failed = 0
with tempfile.TemporaryDirectory() as d:
    whole = CASES["three whole runs"][1]
    tries = [(name, there, runs, []) for name, (there, runs) in CASES.items()]
    tries += [("three whole runs, and the maker's files are here", True, whole, EVERY), ("none, and they are here", False, [], EVERY),
              ("only what an installation has saved is here", True, whole, ["PARTS"])]
    checks = [(name, lambda top, there=there, runs=runs, maker=maker: wrong(there, *small(top, runs)(["--dry-run"], maker), maker))
              for name, there, runs, maker in tries]
    checks += [("they are here, and a test skips itself", skipped), ("released after that dry run", lambda top: after(top, EVERY, EVERY)),
               ("released by somebody who does not say where the maker's files are", lambda top: after(top, EVERY, [])),
               ("released without them", lambda top: after(top, [], [])),
               ("released with them after a dry run without them", lambda top: after(top, [], EVERY))]
    for i, (name, check) in enumerate(checks):
        bad = check(Path(d) / str(i))
        failed += bool(bad)
        print(f"{'FAIL' if bad else 'ok  '}  {name}" + "".join(f"\n      {b}" for b in bad), flush=True)
need, named = only_here()
failed += need != named or not need
print(f"{'FAIL' if need != named or not need else 'ok  '}  what needs the maker's files is tested here: {' '.join(sorted(need ^ named) or sorted(named))}")
sys.exit(failed > 0)
