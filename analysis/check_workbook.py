"""Recalculate deliverables/calculations.xlsx with an independent formula engine
and check every quoted figure against capacity/model.py.

    pip install formulas openpyxl
    python analysis/check_workbook.py

Two implementations of the same arithmetic (Python and Excel formulas) that
agree to 1e-6 relative are much harder to get wrong than one.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import formulas
import openpyxl

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from capacity.model import run  # noqa: E402

XLSX = ROOT / "deliverables" / "calculations.xlsx"


def workbook_values() -> dict[str, float]:
    wb = openpyxl.load_workbook(XLSX)
    model = formulas.ExcelModel().loads(str(XLSX)).finish()
    sol = model.calculate()
    flat: dict[str, object] = {}
    for k, v in sol.items():
        key = k.upper().replace("$", "")
        flat[key] = v.value[0][0] if hasattr(v, "value") else v
    out = {}
    for name, dn in wb.defined_names.items():
        sheet, cell = dn.attr_text.rsplit("!", 1)
        key = f"'[{XLSX.name.upper()}]{sheet.strip(chr(39)).upper()}'!{cell.replace('$', '').upper()}"
        if key in flat:
            out[name] = float(flat[key])
    return out


def expected() -> dict[str, float]:
    r = run()
    b1 = {(c["model"], c["kv_bits"]): c["sequences"] for c in r["B1"]}
    b1a = {(c["model"], c["kv_bits"]): c["sequences"] for c in r["B1_overhead_on_weights"]}
    s = r["B2_serving"]
    f = r["F1"]
    e = {
        "conc16_L": b1[("Model L", 16)], "conc8_L": b1[("Model L", 8)],
        "conc16_XL": b1[("Model XL", 16)], "conc8_XL": b1[("Model XL", 8)],
        "concalt16_L": b1a[("Model L", 16)], "concalt8_L": b1a[("Model L", 8)],
        "concalt16_XL": b1a[("Model XL", 16)], "concalt8_XL": b1a[("Model XL", 8)],
        "pf_ratio_L": r["B2_prefill_result_day"]["L"]["ratio"],
        "trigger": r["B4_second_gpu_trigger_gpu_s_per_chat"],
        "bk_tot": r["B3"]["backlog"]["total_h"], "bk_nights": r["B3"]["backlog"]["nights"],
        "nt_tot": r["B3"]["nightly"]["total_h"],
        "chats_y": f["annual_chats"], "tco_1": f["onprem_1gpu"]["total"], "tco_2": f["onprem_2gpu"]["total"],
        "pw_1": f["onprem_1gpu"]["power_and_cooling"], "pw_2": f["onprem_2gpu"]["power_and_cooling"],
        "ctco_spec": f["cloud_as_specified"]["total"], "ctco_opt": f["cloud_optimised"]["total"],
        "cpk_spec": f["cloud_as_specified"]["inr_per_1000_chats"], "cpk_opt": f["cloud_optimised"]["inr_per_1000_chats"],
        "u_chat_1": f["unit_1gpu"]["inr_per_1000_chats"], "u_res_1": f["unit_1gpu"]["inr_per_resume"],
        "u_chat_2": f["unit_2gpu"]["inr_per_1000_chats"],
        "be_incl": f["breakeven_chats_per_day"]["incl_workstation"],
        "be_sunk": f["breakeven_chats_per_day"]["workstation_sunk"],
        "rent_rev": r["F2"]["revenue_inr"], "rent_contrib": r["F2"]["contribution_inr"],
    }
    for k, key in (("normal", "normal"), ("season", "season"), ("result", "result_day")):
        e[f"ch_{k}"] = r["B2_load"][key]["chats_per_hour"]
        e[f"rps_{k}"] = r["B2_load"][key]["requests_per_s"]
        e[f"pts_{k}"] = r["B2_load"][key]["prompt_tok_s"]
        e[f"cards_c_{k}"] = r["B2_cards_needed_M"][key]["conservative"]
        e[f"cards_e_{k}"] = r["B2_cards_needed_M"][key]["expected"]
    for m in ("S", "M", "L", "XL"):
        for o in ("spec", "opt"):
            v = s[f"{m}_{o}"]
            n = f"{m}_{o}"
            e[f"batch_{n}"] = v["batch"]
            e[f"cap_{n}"] = v["chats_per_hour_capacity"]
            e[f"capo_{n}"] = v["chats_per_hour_overlap"]
            e[f"p95b1_{n}"] = v["p95_answer_s_at_batch1"]
    v = s["M_opt_with_encoders"]
    e.update(batch_M_prod=v["batch"], cap_M_prod=v["chats_per_hour_capacity"],
             capo_M_prod=v["chats_per_hour_overlap"], gpc_M_prod=v["gpu_s_per_chat"],
             gpco_M_prod=v["gpu_s_per_chat_overlap"])
    return e


def main() -> int:
    got, want = workbook_values(), expected()
    bad = 0
    for k, w in sorted(want.items()):
        g = got.get(k)
        ok = g is not None and math.isclose(g, w, rel_tol=1e-6, abs_tol=1e-9)
        bad += not ok
        print(f"{'ok ' if ok else 'BAD'} {k:<16} workbook {g!s:<22} python {w}")
    print(f"\n{len(want) - bad}/{len(want)} figures agree")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
