"""Standard library utilities for a historical scene. Requires Python 3.9+."""
import argparse
import csv
import json
import math
from pathlib import Path
import sys

import interfaces
from lookdev_check import load
from interfaces import digest

BASE_CHECKS = ("依据与尺度", "造型", "装配", "UV与表面", "合入", "重开")
ENGINE_CHECKS = ("引擎", "移动")
LOOK_CHECKS = ("基线", "候选", "材质通道", "遮蔽核查", "光照与曝光", "后处理对照", "移动复核")


def init(args):
    root = args.root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    tabs = {
        'Evidence.csv': 'id,对象,年代,视角,来源或文件,可确认,无法确认,置信度,复用条件,决策',
        'Modules.csv': 'id,区域,父级,参考编号,母网格,实例,接口和枢轴,最近视距,三角面,材质槽,状态,路径,子件清单,目标等级,预计像素,工法与风险,工时估计,验收机位,依赖,关键接口',
        'Interfaces.csv': ','.join(interfaces.FIELDS),
        'Cameras.csv': 'id,场景,世界变换,视场角,宽高,曝光,光照,白平衡,观察距离,设备与画质,对比文件',
        'Materials.csv': 'id,模块,基材,覆盖层,UV层,目标像素每米,实测像素每米,分辨率,BaseColor,Normal,ORM,其他源图,通道约定与色彩空间,实际驻留,复核结果,工艺与物理尺度,遮蔽分工,母材质与实例,覆盖关系,重导依赖',
        'Lookdev.csv': ','.join(('id','版本','机位','观察目标',*LOOK_CHECKS,'实机读回','结论','说明')),
        'Checks.csv': ','.join(('id','版本',*BASE_CHECKS,*ENGINE_CHECKS,'结论','说明')),
        'Review.csv': '版本,基线,修改范围,机位,结果,风险,用户决定,恢复点,下一步',
        'Release.csv': '类别,路径,依赖,重开检查,哈希,恢复说明',
    }
    tabs['STATE.md'] = '# ' + (args.name or root.name) + '\n\n' + '\n\n'.join(
        '## ' + title + '\n' for title in ['对象、年代和允许变体','可达区域与排除项','单位、坐标、轴向与主尺度','目标等级、设备、分辨率与性能','当前阶段、批准节点与母版路径','样段、风险、最近观察条件与检验路线','史料冲突与可逆假设','下一步与验收方法'])
    created = []
    children = ['Evidence','Blender','Textures','Exports','Unreal','Reviews','Release']
    for key in list(tabs) + children:
        if (root/key).is_symlink():
            raise ValueError('拒绝写入符号链接 '+key)
    for key in children:
        (root/key).mkdir(exist_ok=True)
    for name, body in tabs.items():
        try:
            with (root/name).open('x', encoding='utf-8') as dst:
                dst.write(body+'\n')
            created.append(name)
        except FileExistsError:
            if not (root/name).is_file():
                raise
    return dict(root=str(root), created=created)

def project(args):
    lengths = (args.width, args.distance, args.diameter, args.error)
    if not all(math.isfinite(v) and v > 0 for v in lengths) or not 0 < args.hfov < 180:
        raise ValueError("尺寸、距离和误差必须是有限正数，水平视场须在 0 到 180 度之间")
    px = args.width * args.diameter / (2 * args.distance * math.tan(math.radians(args.hfov) / 2))
    if not math.isfinite(px) or px <= 0:
        raise ValueError("投影超出数值范围")
    # r(1-cos(pi/n)) = diameter_px * sin(pi/(2n))^2
    angle = math.asin(math.sqrt(min(1, args.error / px)))
    if angle == 0:
        raise ValueError("误差过小")
    n = max(3, math.ceil(math.pi / (2 * angle)))
    return dict(diameter_px=px, min_segments=n, chord_error_px=px*math.sin(math.pi/(2*n))**2)


def read_table(path, required):
    with path.open(encoding="utf-8-sig", newline="") as src:
        reader = csv.DictReader(src)
        names = reader.fieldnames or []
        if len(names) != len(set(names)) or not set(required).issubset(names):
            raise ValueError(f"{path.name} 列名重复或缺少 {sorted(set(required)-set(names))}")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"{path.name} 第 {reader.line_num} 行列数错误")
            if any(v.strip() for v in row.values()):
                yield {k: v.strip() for k, v in row.items()}


def evidence_file(root, value):
    relative = Path(value)
    try:
        path = (root / relative).resolve(strict=True)
        if (not relative.is_absolute() and path.is_relative_to(root)
                and path.is_file() and path.stat().st_size):
            return path
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def lookdev(root, version, selected, modules, engine):
    # Each planned module/view pair needs a result, even if several share a screenshot.
    cameras = set()
    for row in read_table(root / "Cameras.csv", ["id"]):
        key = row["id"]
        if not key or key in cameras:
            raise ValueError(f"Cameras.csv 机位编号缺失或重复 {key!r}")
        cameras.add(key)
    todo = set()
    for key in selected:
        ids = [s.strip() for s in modules[key].get("验收机位", "").split("|")]
        if not all(ids) or len(ids) != len(set(ids)) or not set(ids).issubset(cameras):
            raise ValueError(f"Modules.csv {key} 缺少有效的验收机位，多个编号用 | 分隔")
        todo.update((key, view) for view in ids)
    columns = list(LOOK_CHECKS) + (["实机读回"] if engine else [])
    observed = set()
    errors = []
    for row in read_table(root / "Lookdev.csv", ["id", "版本", "机位", "观察目标", "结论"] + columns):
        if not row["版本"]:
            raise ValueError("Lookdev.csv 缺少版本")
        if row["版本"] != version:
            continue
        key, view = pair = row["id"], row["机位"]
        if key not in modules or view not in cameras or pair in observed:
            raise ValueError(f"Lookdev.csv 本版对象或机位未知或重复 {pair}")
        observed.add(pair)
        if key not in selected:
            continue
        if pair not in todo:
            raise ValueError(f"请在 Modules.csv 登记额外的验收机位 {pair}")
        faults = []
        if row["结论"] != "通过" or not row["观察目标"]:
            faults.append("观察目标为空或结论未通过")
        files = {col: evidence_file(root, row[col]) for col in columns}
        faults.extend(f"{col} 缺少有效的项目内证据" for col, p in files.items() if p is None)
        a, b = files["基线"], files["候选"]
        if a and b and (a.samefile(b) or digest(a) == digest(b)):
            faults.append("基线和候选内容相同，不能证明外观变化")
        if faults:
            errors.append(dict(id=key, camera=view, issues=faults))
    for key, view in sorted(todo - observed):
        errors.append(dict(id=key, camera=view, issues=["缺少本版对照"]))
    return dict(ok=not errors, planned=len(todo), recorded=len(todo & observed), issues=errors)


def gate(args):
    root = args.root.expanduser().resolve(strict=True)
    version = args.version.strip()
    if not version:
        raise ValueError("需要明确版本")
    modules = {}
    expected = set()
    for row in read_table(root / "Modules.csv", ["id"]):
        key = row["id"]
        if not key or key in expected:
            raise ValueError(f"Modules.csv 编号缺失或重复 {key!r}")
        expected.add(key)
        modules[key] = row
    if not expected:
        raise ValueError("Modules.csv 无模块")
    selected = set(args.sample) if args.sample else expected
    if selected - expected:
        raise ValueError(f"样段未登记 {sorted(selected - expected)}")
    columns = list(BASE_CHECKS) + (list(ENGINE_CHECKS) if args.engine else [])
    checks = {}
    for row in read_table(root / "Checks.csv", ["id", "版本", "结论"] + columns):
        if not row["版本"] or not row["id"]:
            raise ValueError("Checks.csv 存在未标版本或编号的检查项")
        if row["版本"] != version:
            continue
        key = row["id"]
        if key not in expected or key in checks:
            raise ValueError(f"Checks.csv 本版未知或重复模块 {key!r}")
        checks[key] = row
    issues = {}
    for key in sorted(selected):
        if key not in checks:
            issues[key] = ["未登记本版检查"]
            continue
        row = checks[key]
        errors = [] if row["结论"] == "通过" else ["结论未通过"]
        for column in columns:
            if not evidence_file(root, row[column]):
                errors.append(f"{column} 缺少有效的项目内证据")
        if errors:
            issues[key] = errors
    result = dict(ok=not issues, version=version, scope="sample" if args.sample else "all",
                  engine=args.engine, listed=len(expected), checked=len(selected),
                  outside_scope=sorted(expected-selected), issues=issues)
    if args.lookdev:
        extra = lookdev(root, version, selected, modules, args.engine)
        result["lookdev"] = extra
        result["ok"] = result["ok"] and extra["ok"]
    result["records_ok"] = result["ok"]
    result["scope_note"] = "核对已登记证据，不自动判断美术质量或用户认可"
    planned = any(modules[k].get("关键接口", "") not in ("", "-") for k in selected)
    ledger = root / "Interfaces.csv"
    if not planned and ledger.is_file():
        planned = any(r["版本"] == version and (r["模块"] in selected or not args.sample)
                      for r in read_table(ledger, interfaces.FIELDS))
    if args.interfaces or planned:
        checks = interfaces.review(root, version, selected, modules, read_table)
        result["interfaces"] = checks
        result["records_ok"] &= checks["records_ok"]
        result["ok"] &= checks["ok"]
    return result


def perf(args):
    if args.warmup < 0 or not math.isfinite(args.target) or args.target <= 0:
        raise ValueError('预热帧数必须非负，目标帧率必须为正数')
    values = []
    with args.csv.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or reader.fieldnames.count(args.column) != 1:
            raise ValueError('找不到唯一的帧时间列 '+args.column)
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f'第 {reader.line_num} 行字段数与列名不一致')
            raw = row[args.column]
            val = float(raw or 'nan')
            if not math.isfinite(val) or val <= 0:
                raise ValueError(f'第 {reader.line_num} 行帧时间无效')
            values.append(val)
    values = sorted(values[args.warmup:])
    n = len(values)
    if not n:
        raise ValueError('预热后没有有效样本')
    budget = 1000/args.target
    over = sum(v > budget for v in values)
    total = math.fsum(values)
    return dict(samples=n, warmup=args.warmup, seconds=total/1000, average_fps=1000*n/total,
                p95_ms=values[math.ceil(.95*n)-1],p99_ms=values[math.ceil(.99*n)-1],
                worst_ms=values[-1],budget_ms=budget,over=over,over_percent=100*over/n)

def recheck(args):
    """Propagate file changes through a small, explicitly declared dependency graph."""
    root = args.root.resolve(strict=True)
    baseline = load(args.index)
    jobs = load(args.jobs)
    budget = args.budget_mib
    if budget is not None and (not math.isfinite(budget) or budget <= 0):
        raise ValueError("作业可用内存须为有限正数")
    pending, results, hashes = set(), {}, {}
    for key, job in jobs.items():
        if not key.strip() or not isinstance(job, dict) or job.keys() - {"inputs", "outputs", "needs", "peak_mib"}:
            raise ValueError(f"无效作业 {key}")
        for field in ("inputs", "outputs", "needs"):
            seq = job.get(field, [])
            if not isinstance(seq, list) or not all(interfaces.name(x) for x in seq):
                raise ValueError(f"{key} 的 {field} 须为非空字符串列表")
        if not job.get("inputs") and not job.get("needs"):
            raise ValueError(f"{key} 缺少输入或上游")
        peak = job.get("peak_mib")
        if peak is not None and (not interfaces.number(peak) or peak <= 0):
            raise ValueError(f"{key} 的实测峰值无效")

    def visit(key):
        if key in results:
            return results[key]["recheck"]
        if key in pending or key not in jobs:
            raise ValueError(f"循环或未知依赖 {key}")
        pending.add(key)
        job = jobs[key]
        upstream = [n for n in job.get("needs", []) if visit(n)]
        changed, missing = [], []
        for path in job.get("inputs", []) + job.get("outputs", []):
            file = root / path
            if Path(path).is_absolute() or not file.resolve().is_relative_to(root):
                raise ValueError(f"文件越界 {path}")
            if not file.is_file() or file.is_symlink():
                missing.append(path)
            else:
                if path not in hashes:
                    hashes[path] = digest(file)
                if hashes[path] != baseline.get(path):
                    changed.append(path)
        needed = bool(changed or missing or upstream)
        peak = job.get("peak_mib")
        state = "未比较"
        if budget is not None:
            state = "先测峰值" if peak is None else ("拆批复测" if peak > budget else "预算内")
        results[key] = dict(recheck=needed, changed=changed, missing=missing, upstream=upstream,
                            peak_mib=peak, budget=state)
        pending.remove(key)
        return needed

    for key in jobs:
        visit(key)
    return dict(jobs=results, recheck=[k for k, v in results.items() if v["recheck"]])


def files(args):
    root = args.root.expanduser().resolve(strict=True)
    out = args.index.expanduser().absolute()
    if not root.is_dir() or out.is_symlink() or out.resolve().is_relative_to(root):
        raise ValueError('清单须在目标目录之外，不能使用链接')
    current = {}
    for p in sorted(root.rglob('*')):
        if p.is_symlink() or not (p.is_file() or p.is_dir()):
            raise ValueError('发现链接或特殊文件，请先确认依赖 '+str(p))
        if p.is_file():
            current[p.relative_to(root).as_posix()] = digest(p)
    if not current:
        raise ValueError('目录为空')
    if args.action=='manifest':
        with out.open('x',encoding='utf-8') as dst:
            json.dump(current,dst,ensure_ascii=False,indent=2)
        return dict(count=len(current),manifest=str(out))
    previous=json.loads(out.read_text(encoding='utf-8'))
    if not isinstance(previous,dict) or not previous:
        raise ValueError('清单格式错误')
    return dict(ok=current==previous, count=len(current),missing=sorted(previous.keys()-current.keys()),
                added=sorted(current.keys()-previous.keys()),
                changed=sorted(k for k in current.keys() & previous.keys() if current[k]!=previous[k]))

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    modes=cli.add_subparsers(dest='action',required=True)
    a=modes.add_parser('init',help='创建目录与台账，保留同名文件')
    a.add_argument('root',type=Path)
    a.add_argument('--name')
    a.set_defaults(func=init)
    a=modes.add_parser('project',help='估算正对圆的像素直径与最少整圈边数')
    a.add_argument('--width',type=int,required=True,help='水平像素数')
    for name in ('hfov', 'distance', 'diameter', 'error'):
        a.add_argument('--'+name,type=float,required=True)
    a.set_defaults(func=project)
    a=modes.add_parser('gate',help='核对指定版本逐模块验收结论与证据文件')
    a.add_argument('root',type=Path)
    a.add_argument('--version',required=True)
    a.add_argument('--sample',nargs='+',metavar='ID')
    a.add_argument('--engine',action='store_true')
    a.add_argument('--lookdev',action='store_true',help='另按计划机位核对材质、灯光与后处理证据')
    a.add_argument('--interfaces',action='store_true',help='要求关键接口、装配实测与视觉记录')
    a.set_defaults(func=gate)
    a=modes.add_parser('perf',help='对一列逐帧毫秒统计，百分位使用最近秩')
    a.add_argument('csv',type=Path)
    a.add_argument('--column',default='frame_ms')
    a.add_argument('--target',type=float,required=True)
    a.add_argument('--warmup',type=int,default=0)
    a.set_defaults(func=perf)
    a=modes.add_parser('recheck',help='按输入摘要与依赖列出复测建议，只读，不启动作业')
    a.add_argument('root',type=Path)
    a.add_argument('jobs',type=Path)
    a.add_argument('index',type=Path, help='上次验收时保存的 manifest')
    a.add_argument('--budget-mib',type=float,help='为单个作业预留的净峰值预算')
    a.set_defaults(func=recheck)
    for cmd in ['manifest','verify']:
        a=modes.add_parser(cmd,help='创建或核验目录外的 SHA-256 清单')
        a.add_argument('root',type=Path)
        a.add_argument('index',type=Path)
        a.set_defaults(func=files)
    args=cli.parse_args()
    try:
        result=args.func(args)
    except (OSError,ValueError,RuntimeError,OverflowError,csv.Error) as exc:
        cli.error(str(exc))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result.get('ok',True) else 1

if __name__=='__main__':
    sys.exit(main())
