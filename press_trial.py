import argparse
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from press.rig import PressReading, PressRig, PressUnavailable, RigControls, StaleChannel
from fitting.observations import MarkReading
from fitting.session import open_fit, read_marks
from plates.edition import freeze, parse_layout
from plates.layout import Cell
from workbench.http import _demo, connect_database, initialize_database, serve
from workbench.paper import run_paper_demo
from workbench.samples import initialize_samples


def expect(actual, expected):
    if actual != expected:
        raise RuntimeError(f"压台演练期望 {expected!r}，实得 {actual!r}")


def refused(operation, error):
    try:
        operation()
    except error:
        return
    raise RuntimeError(f"压台演练未收到 {error.__name__}")


def exercise(path_for):
    readings = []
    for mode, physical_count in (("after", 1), ("drop", 0)):
        path = path_for(mode)
        press, operator = PressRig(path), RigControls(path)
        operator.fault_next(mode)
        refused(lambda: press.pulse(1, 2, 0, "blue"), PressUnavailable)
        refused(press.read, PressUnavailable)
        if mode == "drop":
            expect(operator.idle_step(), True)
        operator.restore()
        readings.append(PressRig(path).read())
        expect(len(operator.physical_strokes()), physical_count)
    expect(readings, [PressReading(1, 1, frozenset())] * 2)
    print("蓝层空格两次失答演练，读数同为 1、边条均无痕，实际落压分别为 1 次和 0 次。")

    path = path_for("witness")
    press, operator = PressRig(path), RigControls(path)
    press.interlock(True)
    expect(operator.idle_step(), False)
    expect(press.read(), PressReading(1, 0, frozenset()))
    press.interlock(False)
    expect(operator.idle_step(), True)
    expect(press.read(), PressReading(1, 1, frozenset()))
    expect(press.pulse(1, 2, 0, "blue", mark="A"), PressReading(1, 2, frozenset({"A"})))
    expect(operator.physical_strokes(), ((2, 0, "blue", "A"),))

    counts = []
    for name, release_first in (("early", True), ("late", False)):
        path = path_for(name)
        press, operator = PressRig(path), RigControls(path)
        operator.fault_next("delay")
        refused(lambda: press.pulse(1, 2, 0, "blue"), PressUnavailable)
        expect(operator.physical_strokes(), ())
        if release_first:
            expect(operator.release(1), 1)
        RigControls(path).restore()
        reopened = PressRig(path)
        expect(reopened.isolate(1), 2)
        expect(reopened.isolate(1), 2)
        expect(operator.release(1), 0)
        refused(lambda: reopened.pulse(1, 2, 0, "blue"), StaleChannel)
        count = len(operator.physical_strokes())
        expect(reopened.read(), PressReading(2, count, frozenset()))
        counts.append(count)
    expect(counts, [1, 0])
    print("空踩联锁和同冲程边条读数已核对。隔离前释放旧指令落压 1 次，隔离后释放落压 0 次。")


def check_fixture():
    with TemporaryDirectory() as folder:
        exercise(lambda name: Path(folder) / f"{name}.sqlite3")


def main():
    parser = argparse.ArgumentParser(description="榆桥工坊外接压台演练")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fixture")
    commands.add_parser("verify")
    commands.add_parser("demo")
    start = commands.add_parser("serve")
    start.add_argument("--host", choices=["127.0.0.1"], default="127.0.0.1")
    start.add_argument("--port", type=int, default=8000)
    start.add_argument("--db", type=Path, default=Path("workshop.sqlite3"))
    args = parser.parse_args()
    if args.command == "serve":
        with closing(connect_database(args.db)) as db:
            initialize_database(db)
            initialize_samples(db)
        PressRig(f"{args.db}.press")
        serve(args.db, args.host, args.port)
        return 0

    check_fixture()
    if args.command == "verify":
        from check_project import main as check_project
        return check_project()
    if args.command == "demo":
        with TemporaryDirectory() as folder:
            db_path = Path(folder) / "workshop.sqlite3"
            with closing(connect_database(db_path)) as db:
                initialize_database(db)
                initialize_samples(db)
                edition = freeze(
                    db, *parse_layout({
                        "size": 3,
                        "layers": {"red": [[0, 0]], "blue": [[0, 0]]},
                        "marks": [{"cell": [0, 0], "code": "梨"}, {"cell": [2, 2], "code": "月"}],
                    }))
                fit = open_fit(db, edition.edition_id)
                read_marks(db, fit.fit_id, MarkReading(Cell(0, 0), "梨"))
                paper_fit = fit.fit_id
            rig_path = Path(f"{db_path}.press")
            rig, controls = PressRig(rig_path), RigControls(rig_path)
            with closing(connect_database(db_path)) as db:
                _, signoff = run_paper_demo(db, rig, controls, paper_fit)
            strokes = controls.physical_strokes()
            print(f"外接压台纸签件 {signoff['signoff_id']}：实压 {len(signoff['actions'])} 笔，"
                  f"放向 {signoff['orientation']}，实际冲程 {strokes}。")
            print("蓝层空格无墨也计入动作；失答续办同号同参，整纸仅红有着色，蓝层仍缺左上。")
            with closing(connect_database(db_path)) as db:
                _demo(db)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
