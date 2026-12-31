"""Temporary: show the order of hooks when the record is missing."""
import time
from test_grok_plugin_cli import *
from test_grok_plugin_cli import _steps, _done, _runs, _problems

PRE = '''
import sys, time, atexit, os
_ev = next((a for a in sys.argv[::-1] if a[:1].isupper()), "?")
def _l(m):
    with open(%r, "a") as f: f.write("%%.2f %%s %%s %%s\\n" %% (time.time(), os.getpid(), _ev, m))
if "hook" in sys.argv:
    _l("start"); atexit.register(lambda: _l("end"))
'''
LOG = '''
def _z(m):
    import traceback
    with open(%r, "a") as f: f.write("%%.2f %%s     %%s\\n" %% (time.time(), os.getpid(), m))
'''


@pytest.mark.parametrize("n", range(int(os.environ.get("NN","14"))))
def test_d(grok, checkout, installed, tmp_path, n):
    log = tmp_path / "l.txt"
    f = checkout / "integrations/grok/realityrode.py"
    f.write_text(f.read_text(encoding="utf-8").replace("import io\n", PRE % str(log) + "import io\n", 1), encoding="utf-8")
    h = checkout / "packages/pipeline/src/pipeline/claude_hook.py"
    s = h.read_text(encoding="utf-8")
    s = s.replace("EVENTS = (", LOG % str(log) + "\nEVENTS = (", 1)
    s = s.replace("        for failures, key in sorted(waiting):", "        _z(f'sweep waiting={waiting}')\n        for failures, key in sorted(waiting):", 1)
    s = s.replace("                except Exception:  # One bad", "                    _z('sweep recorded')\n                except Exception:  # One bad", 1)
    s = s.replace("                    state[\"failures\"] = failures + 1", "                    import traceback; _z('SWEEP FAILED ' + traceback.format_exc()[-1500:])\n                    state[\"failures\"] = failures + 1", 1)
    assert s.count("_z(") == 4, s.count("_z(")
    h.write_text(s, encoding="utf-8")

    def note(m):
        with open(log, "a") as o:
            o.write("%.2f == %s\n" % (time.time(), m))

    change = {"file_path": "old.py", "old_string": "x = 1", "new_string": "x = 2"}
    note("run1")
    first = grok.run("Implement the login form", _steps(LOOK, call("add", "write", file_path="src/a.py", content="x\n"),
                     call("read", "read_file", target_file="old.py"), call("change", "search_replace", **change)))
    d = installed / "grok-sessions" / first.session
    note(f"exit1 ended={(d / 'ended').exists()}")
    grok.run("Review the diff", _steps(LOOK), "--resume", first.session)
    note(f"exit2 ended={(d / 'ended').exists()}")
    grok.run("Implement something else", _done)
    count = len(_runs(installed))
    note(f"exit3 runs={count} ended={(d / 'ended').exists()} files={sorted(p.name for p in d.glob('*'))}")
    time.sleep(4)
    note(f"later runs={len(_runs(installed))} problems={_problems(installed)}")
    lines = log.read_text().splitlines()
    zero = float(lines[0].split()[0])
    text = []
    for line in lines:
        head, _, rest = line.partition(" ")
        try:
            text.append("%7.2f %s" % (float(head) - zero, rest))
        except ValueError:
            text.append(line)
    print(f"##### n={n} runs={count}")
    print("\n".join(text))
    assert count == 1
