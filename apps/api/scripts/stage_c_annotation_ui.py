"""阶段 C 双盲评分表的本地人工评分辅助页面。

一次只服务一名评分员的 CSV，逐行展示盲评 panel 图片并自动保存评分。
工具只读取评分表与盲评图片，不读取 bindings 与 reveal-map；保存时只写
评分列（三态评分、final_selection、note），身份列与 identity_hash 原样保留。

用法：

    cd apps/api
    uv run python scripts/stage_c_annotation_ui.py \
      --sheet runs/stage-c/stage-c-calibration-v1/annotation/rater-a.csv \
      --images-root runs/stage-c/stage-c-calibration-v1/calibration
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import tempfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import stage_c_annotation  # noqa: E402

TRISTATE_VALUES = {"", "1", "0", "unknown"}

INDEX_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>阶段 C 盲评评分</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; font-family: -apple-system, "PingFang SC", sans-serif;
         background: #f3f4f6; color: #111827; }
  header { position: sticky; top: 0; z-index: 10; background: #111827; color: #f9fafb;
           padding: 10px 16px; display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
  header .meta { font-size: 13px; color: #d1d5db; }
  header .meta b { color: #fff; }
  #progress-outer { flex: 1; min-width: 160px; height: 8px; background: #374151;
                    border-radius: 4px; overflow: hidden; }
  #progress-inner { height: 100%; width: 0; background: #34d399; transition: width .2s; }
  #save-status { font-size: 12px; min-width: 90px; }
  button { border: 0; border-radius: 6px; padding: 6px 14px; cursor: pointer;
           background: #2563eb; color: #fff; font-size: 14px; }
  button:disabled { background: #4b5563; cursor: default; }
  select { padding: 5px 8px; border-radius: 6px; border: 1px solid #d1d5db; }
  main { padding: 16px; max-width: 1500px; margin: 0 auto; }
  .row-info { background: #fff; border-radius: 10px; padding: 12px 16px; margin-bottom: 14px;
              box-shadow: 0 1px 2px rgba(0,0,0,.06); }
  .row-info h2 { margin: 0 0 6px; font-size: 17px; }
  .chip { display: inline-block; background: #eef2ff; color: #3730a3; border-radius: 10px;
          padding: 2px 10px; font-size: 12px; margin: 2px 4px 2px 0; }
  .chip.issue { background: #fef3c7; color: #92400e; font-weight: 600; }
  #panels { display: flex; gap: 14px; flex-wrap: wrap; }
  .panel-card { background: #fff; border-radius: 10px; padding: 12px; flex: 1 1 380px;
                min-width: 340px; box-shadow: 0 1px 2px rgba(0,0,0,.06); }
  .panel-card h3 { margin: 0 0 8px; font-size: 14px; color: #374151; }
  .panel-card img { width: 100%; border-radius: 8px; cursor: zoom-in; display: block;
                    background: #e5e7eb; }
  .q { margin-top: 10px; }
  .q .label { font-size: 13px; font-weight: 600; margin-bottom: 4px; }
  .q .hint { font-weight: 400; color: #6b7280; font-size: 12px; }
  .opts { display: flex; gap: 6px; }
  .opts label { border: 1px solid #d1d5db; border-radius: 6px; padding: 4px 12px;
                font-size: 13px; cursor: pointer; user-select: none; }
  .opts input { display: none; }
  .opts label.checked { background: #2563eb; border-color: #2563eb; color: #fff; }
  .opts label.checked.bad { background: #dc2626; border-color: #dc2626; }
  .final { background: #fff; border-radius: 10px; padding: 12px 16px; margin-top: 14px;
           box-shadow: 0 1px 2px rgba(0,0,0,.06); }
  .final textarea { width: 100%; margin-top: 8px; border: 1px solid #d1d5db; border-radius: 6px;
                    padding: 8px; font-size: 13px; font-family: inherit; }
  .nav { display: flex; gap: 10px; justify-content: space-between; margin-top: 14px; }
  #zoom { position: fixed; inset: 0; z-index: 50; background: rgba(0,0,0,.9); display: none;
          overflow: auto; cursor: zoom-out; text-align: center; }
  #zoom img { max-width: none; }
</style>
</head>
<body>
<header>
  <button id="prev-btn">← 上一行</button>
  <select id="row-jump"></select>
  <button id="next-btn">下一行 →</button>
  <span class="meta" id="head-meta"></span>
  <div id="progress-outer"><div id="progress-inner"></div></div>
  <span class="meta" id="progress-text"></span>
  <span id="save-status"></span>
</header>
<main>
  <div class="row-info" id="row-info"></div>
  <div id="panels"></div>
  <div class="final">
    <div class="q">
      <div class="label">final_selection
        <span class="hint">选择最佳可交付 panel；均不可交付选 none；无法判断选 unknown</span>
      </div>
      <div class="opts" id="final-opts"></div>
    </div>
    <textarea id="note" rows="2" placeholder="note（可选）"></textarea>
  </div>
  <div class="nav">
    <button id="prev-btn-2">← 上一行</button>
    <button id="next-btn-2">下一行 →</button>
  </div>
</main>
<div id="zoom"><img id="zoom-img"></div>
<script>
let sheet = null;
let current = 0;
let saveTimer = null;

const FIELDS = [
  ["deliverable", "deliverable", "图片整体是否可直接交付（1=可交付）"],
  ["target_issue_improved", "target_issue_improved", "目标问题是否消除或明显改善（1=改善）"],
  [
    "protected_region_drift",
    "protected_region_drift",
    "非目标保护区域是否出现有害漂移（1=有漂移）",
  ],
];
const TRISTATE_OPTS = [["1", "1"], ["0", "0"], ["unknown", "unknown"]];

async function load() {
  const resp = await fetch("/api/sheet");
  sheet = await resp.json();
  const jump = document.getElementById("row-jump");
  sheet.rows.forEach((row, i) => {
    const opt = document.createElement("option");
    opt.value = i;
    opt.textContent = `#${row.row_number} ${row.case_id} [${row.output_index}]`;
    jump.appendChild(opt);
  });
  jump.addEventListener("change", () => { current = Number(jump.value); render(); });
  document.getElementById("head-meta").innerHTML =
    `评分员 <b>${sheet.rater_alias}</b> · split <b>${sheet.split}</b>`;
  render();
}

function currentRow() { return sheet.rows[current]; }

function render() {
  const row = currentRow();
  document.getElementById("row-jump").value = current;
  document.getElementById("prev-btn").disabled = current === 0;
  document.getElementById("prev-btn-2").disabled = current === 0;
  document.getElementById("next-btn").disabled = current === sheet.rows.length - 1;
  document.getElementById("next-btn-2").disabled = current === sheet.rows.length - 1;

  const strataChips = Object.entries(row.strata)
    .map(([k, v]) => `<span class="chip">${k}=${v}</span>`).join("");
  document.getElementById("row-info").innerHTML =
    `<h2>#${row.row_number} ${row.case_id} · output_index=${row.output_index}</h2>` +
    `<span class="chip issue">target_issue_group=${row.target_issue_group}</span>` + strataChips;

  const panelsEl = document.getElementById("panels");
  panelsEl.innerHTML = "";
  row.panels.forEach((panel) => {
    const card = document.createElement("div");
    card.className = "panel-card";
    let html = `<h3>${panel.panel_id}（候选 ${panel.slot}）</h3>` +
      `<img src="/images/${panel.image_file}" data-panel="${panel.panel_id}"` +
      ` alt="${panel.panel_id}">`;
    FIELDS.forEach(([field, , hint]) => {
      html += `<div class="q"><div class="label">${field} <span class="hint">${hint}</span></div>` +
        `<div class="opts" data-slot="${panel.slot}" data-field="${field}">` +
        TRISTATE_OPTS.map(([v]) =>
          `<label data-value="${v}" class="${panel[field] === v ? "checked" : ""}">${v}</label>`
        ).join("") + `</div></div>`;
    });
    card.innerHTML = html;
    panelsEl.appendChild(card);
  });

  const finalOpts = document.getElementById("final-opts");
  const finalChoices = row.panels.map((p) => p.panel_id).concat(["none", "unknown"]);
  finalOpts.innerHTML = finalChoices.map((v) =>
    `<label data-value="${v}" class="${row.final_selection === v ? "checked" : ""}">${v}</label>`
  ).join("");
  document.getElementById("note").value = row.note || "";
  updateProgress();
}

function updateProgress() {
  let filled = 0, total = 0;
  sheet.rows.forEach((row) => {
    row.panels.forEach((panel) => {
      FIELDS.forEach(([field]) => { total++; if (panel[field]) filled++; });
    });
    total++; if (row.final_selection) filled++;
  });
  const pct = total ? Math.round(100 * filled / total) : 0;
  document.getElementById("progress-inner").style.width = pct + "%";
  document.getElementById("progress-text").textContent = `${filled}/${total} 格（${pct}%）`;
}

function collectState() {
  return { rows: sheet.rows.map((row) => ({
    row_number: row.row_number,
    panels: row.panels.map((panel) => ({
      slot: panel.slot,
      deliverable: panel.deliverable || "",
      target_issue_improved: panel.target_issue_improved || "",
      protected_region_drift: panel.protected_region_drift || "",
    })),
    final_selection: row.final_selection || "",
    note: row.note || "",
  }))};
}

function scheduleSave() {
  updateProgress();
  const status = document.getElementById("save-status");
  status.textContent = "待保存…";
  clearTimeout(saveTimer);
  saveTimer = setTimeout(save, 400);
}

async function save() {
  const status = document.getElementById("save-status");
  status.textContent = "保存中…";
  const resp = await fetch("/api/save", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(collectState()),
  });
  const result = await resp.json();
  if (result.ok) {
    status.textContent = result.complete ? "已保存 · 校验通过" : "已保存";
    status.style.color = result.complete ? "#34d399" : "#d1d5db";
    if (result.parse_error) {
      status.textContent = "校验失败：" + result.parse_error;
      status.style.color = "#f87171";
    }
  } else {
    status.textContent = "保存失败：" + result.error;
    status.style.color = "#f87171";
  }
}

document.addEventListener("click", (event) => {
  const label = event.target.closest("label[data-value]");
  if (label) {
    const group = label.parentElement;
    group.querySelectorAll("label").forEach((el) => el.classList.remove("checked"));
    label.classList.add("checked");
    const row = currentRow();
    if (group.id === "final-opts") {
      row.final_selection = label.dataset.value;
    } else {
      const panel = row.panels.find((p) => p.slot === Number(group.dataset.slot));
      panel[group.dataset.field] = label.dataset.value;
    }
    scheduleSave();
    return;
  }
  const img = event.target.closest(".panel-card img");
  if (img) {
    const zoom = document.getElementById("zoom");
    document.getElementById("zoom-img").src = img.src;
    zoom.style.display = "block";
    return;
  }
  if (event.target.id === "zoom" || event.target.id === "zoom-img") {
    document.getElementById("zoom").style.display = "none";
  }
});

document.getElementById("note").addEventListener("input", (event) => {
  currentRow().note = event.target.value;
  scheduleSave();
});

function go(delta) {
  current = Math.min(sheet.rows.length - 1, Math.max(0, current + delta));
  render();
  window.scrollTo({ top: 0 });
}
document.getElementById("prev-btn").addEventListener("click", () => go(-1));
document.getElementById("prev-btn-2").addEventListener("click", () => go(-1));
document.getElementById("next-btn").addEventListener("click", () => go(1));
document.getElementById("next-btn-2").addEventListener("click", () => go(1));
document.addEventListener("keydown", (event) => {
  if (event.target.tagName === "TEXTAREA" || event.target.tagName === "SELECT") return;
  if (event.key === "ArrowLeft") go(-1);
  if (event.key === "ArrowRight") go(1);
});

load();
</script>
</body>
</html>
"""


class SheetStore:
    """加载、校验并原子保存一名评分员的 CSV，身份列只读。"""

    def __init__(self, sheet_path: Path, images_root: Path) -> None:
        self.sheet_path = sheet_path
        self.images_root = images_root
        with sheet_path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if tuple(reader.fieldnames or ()) != stage_c_annotation.SHEET_COLUMNS:
                raise stage_c_annotation.StageCAnnotationError(
                    f"CSV 列契约不一致: {sheet_path}"
                )
            self.rows = list(reader)
        if not self.rows:
            raise stage_c_annotation.StageCAnnotationError(f"评分表为空: {sheet_path}")
        aliases = {row["rater_alias"] for row in self.rows}
        if len(aliases) != 1 or not next(iter(aliases)):
            raise stage_c_annotation.StageCAnnotationError("评分表 rater_alias 不唯一或为空")
        self.rater_alias = next(iter(aliases))
        for row in self.rows:
            for index in range(1, stage_c_annotation.MAX_PANELS + 1):
                image_file = row.get(f"panel_{index}_image") or ""
                if not image_file:
                    continue
                candidate = (images_root / image_file).resolve()
                if not candidate.is_file() or images_root.resolve() not in candidate.parents:
                    raise stage_c_annotation.StageCAnnotationError(
                        f"panel 图片不存在或越界: {image_file}"
                    )

    def client_state(self) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        for row in self.rows:
            panels: list[dict[str, Any]] = []
            for index in range(1, stage_c_annotation.MAX_PANELS + 1):
                panel_id = (row.get(f"panel_{index}_id") or "").strip()
                if not panel_id:
                    continue
                panels.append(
                    {
                        "slot": index,
                        "panel_id": panel_id,
                        "image_file": row[f"panel_{index}_image"],
                        **{
                            field: (row.get(f"panel_{index}_{field}") or "").strip()
                            for field in stage_c_annotation.TRISTATE_FIELDS
                        },
                    }
                )
            try:
                strata = json.loads(row["strata_json"])
            except json.JSONDecodeError:
                strata = {}
            rows.append(
                {
                    "row_number": int(row["row_number"]),
                    "case_id": row["case_id"],
                    "output_index": int(row["output_index"]),
                    "target_issue_group": row["target_issue_group"],
                    "strata": strata,
                    "panels": panels,
                    "final_selection": (row.get("final_selection") or "").strip(),
                    "note": row.get("note") or "",
                }
            )
        return {
            "rater_alias": self.rater_alias,
            "split": self.rows[0]["split"],
            "rows": rows,
        }

    def save(self, payload: dict[str, Any]) -> dict[str, Any]:
        incoming = payload.get("rows")
        if not isinstance(incoming, list) or len(incoming) != len(self.rows):
            raise stage_c_annotation.StageCAnnotationError("提交行数与评分表不一致")
        for row, update in zip(self.rows, incoming, strict=True):
            if int(update.get("row_number") or -1) != int(row["row_number"]):
                raise stage_c_annotation.StageCAnnotationError("提交行顺序与评分表不一致")
            panel_slots = {
                index: (row.get(f"panel_{index}_id") or "").strip()
                for index in range(1, stage_c_annotation.MAX_PANELS + 1)
                if (row.get(f"panel_{index}_id") or "").strip()
            }
            updates_by_slot: dict[int, dict[str, Any]] = {}
            for panel_update in update.get("panels") or []:
                slot = int(panel_update.get("slot") or -1)
                if slot not in panel_slots:
                    raise stage_c_annotation.StageCAnnotationError(f"非法 panel 槽位: {slot}")
                updates_by_slot[slot] = panel_update
            for slot, panel_update in updates_by_slot.items():
                for field in stage_c_annotation.TRISTATE_FIELDS:
                    value = str(panel_update.get(field) or "").strip().lower()
                    if value not in TRISTATE_VALUES:
                        raise stage_c_annotation.StageCAnnotationError(
                            f"非法三态取值: {value!r}"
                        )
                    row[f"panel_{slot}_{field}"] = value
            final_selection = str(update.get("final_selection") or "").strip()
            allowed_selection = set(panel_slots.values()) | {"none", "unknown", ""}
            if final_selection not in allowed_selection:
                raise stage_c_annotation.StageCAnnotationError(
                    f"final_selection 非法: {final_selection!r}"
                )
            row["final_selection"] = final_selection
            row["note"] = str(update.get("note") or "")
        self._write_atomic()
        return self._status()

    def _write_atomic(self) -> None:
        handle, temp_name = tempfile.mkstemp(
            dir=self.sheet_path.parent, prefix=".sheet-", suffix=".tmp"
        )
        try:
            with os.fdopen(handle, "w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=stage_c_annotation.SHEET_COLUMNS,
                    extrasaction="raise",
                )
                writer.writeheader()
                writer.writerows(self.rows)
            os.replace(temp_name, self.sheet_path)
        except BaseException:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
            raise

    def _status(self) -> dict[str, Any]:
        filled = 0
        total = 0
        for row in self.rows:
            for index in range(1, stage_c_annotation.MAX_PANELS + 1):
                if not (row.get(f"panel_{index}_id") or "").strip():
                    continue
                for field in stage_c_annotation.TRISTATE_FIELDS:
                    total += 1
                    if (row.get(f"panel_{index}_{field}") or "").strip():
                        filled += 1
            total += 1
            if (row.get("final_selection") or "").strip():
                filled += 1
        status: dict[str, Any] = {"ok": True, "filled": filled, "total": total}
        if filled == total:
            try:
                stage_c_annotation.parse_rating_rows(
                    [dict(row) for row in self.rows], expected_alias=self.rater_alias
                )
                status["complete"] = True
            except stage_c_annotation.StageCAnnotationError as error:
                status["complete"] = False
                status["parse_error"] = str(error)
        else:
            status["complete"] = False
        return status


def _make_handler(store: SheetStore) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            sys.stderr.write("[stage-c-ui] " + format % args + "\n")

        def _send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path == "/":
                body = INDEX_HTML.encode()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/api/sheet":
                self._send_json(store.client_state())
                return
            if path.startswith("/images/"):
                relative = path[len("/images/"):]
                candidate = (store.images_root / relative).resolve()
                root = store.images_root.resolve()
                if root not in candidate.parents or not candidate.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(candidate.stat().st_size))
                self.end_headers()
                with candidate.open("rb") as file:
                    while chunk := file.read(1 << 20):
                        self.wfile.write(chunk)
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path != "/api/save":
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, json.JSONDecodeError):
                self._send_json(
                    {"ok": False, "error": "请求体不是合法 JSON"},
                    HTTPStatus.BAD_REQUEST,
                )
                return
            try:
                self._send_json(store.save(payload))
            except stage_c_annotation.StageCAnnotationError as error:
                self._send_json({"ok": False, "error": str(error)}, HTTPStatus.BAD_REQUEST)

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="阶段 C 盲评评分辅助页面（本地单人使用）")
    parser.add_argument("--sheet", required=True, help="评分员 CSV，如 annotation/rater-a.csv")
    parser.add_argument(
        "--images-root",
        required=True,
        help="盲评图片根目录，panel_x_image 相对它解析，如 calibration/",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        store = SheetStore(Path(args.sheet), Path(args.images_root))
    except stage_c_annotation.StageCAnnotationError as error:
        parser.error(str(error))
    server = ThreadingHTTPServer((args.host, args.port), _make_handler(store))
    print(
        f"[stage-c-ui] 评分员 {store.rater_alias}，共 {len(store.rows)} 行；"
        f"请打开 http://{args.host}:{args.port}/ （Ctrl+C 退出）"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
