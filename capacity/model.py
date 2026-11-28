"""Capacity, latency and cost model for the one-GPU plan (Parts B and F).

Every number quoted in the design note comes out of this file, so the panel can
change one input (VRAM, traffic, price) and re-run:

    python -m capacity.model                 # base case
    python -m capacity.model --vram 96       # what if we had a 96 GB card
    python -m capacity.model --result-day 90000 --tariff 11.5

Units: GB means 10**9 bytes (decimal) everywhere, because Exhibit 3 quotes
weights in GB and NVIDIA quotes "48 GB". If the card is really 48 GiB we have
~7% more room than shown here -- I'd rather be wrong on the safe side.

Pure standard library on purpose: this has to run on anyone's laptop.
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass, field, replace

GB = 1e9


# --------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class LLM:
    name: str
    params_b: float          # billions
    layers: int
    kv_heads: int
    head_dim: int
    w4_gb: float             # weights at 4-bit (Exhibit 3)
    w8_gb: float
    decode_tps_1: float      # single-stream decode, 4-bit (Exhibit 3)
    quality: float           # internal score on 300 questions (Exhibit 3)

    def kv_bytes_per_token(self, kv_bytes: float) -> float:
        # K and V, for every layer, for every KV head (GQA), head_dim each.
        return 2 * self.layers * self.kv_heads * self.head_dim * kv_bytes

    @property
    def eff_bandwidth_gbs(self) -> float:
        """Bandwidth the card actually delivered in the single-stream test.

        At batch 1 decode is memory bound: each token reads all weights once,
        so tokens/s x weight bytes = achieved bandwidth. This calibrates the
        model to *our* card and *our* kernels rather than the datasheet.
        """
        return self.decode_tps_1 * self.w4_gb


MODELS = {
    "S": LLM("Model S", 8, 32, 8, 128, 5.2, 8.9, 118, 0.61),
    "M": LLM("Model M", 14, 40, 8, 128, 8.9, 15.4, 74, 0.72),
    "L": LLM("Model L", 32, 64, 8, 128, 19.0, 34.5, 36, 0.81),
    "XL": LLM("Model XL", 70, 80, 8, 128, 40.5, 73.0, 15, 0.84),
}


@dataclass(frozen=True)
class Inputs:
    # --- hardware (Exhibit 1 + public datasheet) ---
    vram_gb: float = 48.0
    runtime_overhead_frac: float = 0.10       # of total VRAM (case B1)
    # RTX 6000 Ada: ~364 TFLOPS dense FP16 tensor. 4-bit weight-only kernels
    # dequantise to FP16, so prefill runs at the FP16 rate. 50% MFU is what
    # vLLM-class servers reach on long prefills; this is the number I'm least
    # sure of (see note, B2).
    fp16_tflops_dense: float = 364.0
    mfu_prefill: float = 0.50
    # --- Counsellor Assist workload (Exhibit 2) ---
    chats_normal: int = 1_500
    chats_season: int = 22_000
    chats_result_day: int = 60_000
    evening_share: float = 0.70
    evening_hours: float = 4.0
    worst_hour_peak_factor: float = 1.0       # 1.0 = flat inside 7-11 PM
    turns_per_chat: int = 6
    prompt_tokens: int = 3_200
    output_tokens: int = 280
    # --- SLOs (Exhibit 2) ---
    ttft_p95_s: float = 2.5
    full_answer_p95_s: float = 9.0
    # My assumptions for the latency check:
    p95_output_tokens: int = 400              # hard max_tokens cap
    ttft_budget_s: float = 1.5                # leaves 1 s of TTFT headroom
    max_utilisation: float = 0.75             # above this p95 queueing blows up
    # --- my redesign of the request (Part C) ---
    opt_prompt_tokens: int = 1_600            # 350 sys + 300 summary + 4x220 chunks + 70 q
    opt_prefix_hit: float = 0.40              # sys + summary served from prefix cache
    deterministic_share: float = 0.40         # fee/bond/cut-off turns answered from tables
    rerank_pairs_per_turn: int = 16
    rerank_tokens_per_pair: int = 350
    encoder_params_b: float = 0.568           # bge-m3 / bge-reranker-v2-m3 size
    kv_cache_bytes: float = 1.0               # FP8 KV cache in production
    # --- Hirrx (Exhibit 2) ---
    backlog_resumes: int = 240_000
    open_jobs: int = 3_500
    new_resumes_week: int = 4_000
    new_jobs_week: int = 150                  # assumption, not in the case
    resume_tokens: int = 1_900
    jd_tokens: int = 700
    extract_out_tokens: int = 250             # JSON profile
    profile_tokens: int = 400                 # extracted profile fed to reranker
    jd_summary_tokens: int = 300
    rerank_candidates_per_job: int = 200
    eligible_jobs_per_new_resume: int = 300
    night_window_h: float = 8.0               # 11 PM - 7 AM
    night_usable_h: float = 7.0               # minus model swap, backups, warm-up
    # --- money (Exhibit 1) ---
    workstation_inr: float = 14_80_000
    ups_cooling_inr: float = 2_10_000
    upkeep_month_inr: float = 6_500
    second_gpu_inr: float = 8_90_000
    tariff_inr_kwh: float = 9.80
    load_kw: float = 1.2
    idle_kw: float = 0.35
    second_gpu_load_kw: float = 0.30          # RTX 6000 Ada board power
    second_gpu_idle_kw: float = 0.03
    pue: float = 1.4                          # split-AC energy on top of IT load
    my_ctc_month_inr: float = 1_00_000        # PLACEHOLDER - replace with real CTC
    junior_month_inr: float = 55_000
    junior_start_month: int = 5               # Dec-26 = month 1, Apr-27 = month 5
    months: int = 36
    cloud_in_inr_per_m: float = 42.0
    cloud_out_inr_per_m: float = 170.0
    cloud_junior_share: float = 0.5           # less ops work if we rent tokens
    gpu_fail_prob_3y: float = 0.10            # needs a replacement card in 3 years
    # load hours per day (hours with real traffic or batch work)
    load_h_normal: float = 6.5
    load_h_season: float = 12.0
    load_h_result: float = 16.0
    season_days: int = 122                    # June-September
    rent_price_inr_h: float = 85.0
    rent_occupancy: float = 0.40
    rent_hours_per_night: float = 5.0         # 00:30-05:30 block only

    @property
    def f_eff(self) -> float:
        return self.fp16_tflops_dense * 1e12 * self.mfu_prefill


# --------------------------------------------------------------------------
# B1 - KV cache and concurrency
# --------------------------------------------------------------------------
def concurrency(m: LLM, inp: Inputs, kv_bytes: float, seq_tokens: int = 3_500,
                overhead_on: str = "vram") -> dict:
    overhead = inp.runtime_overhead_frac * (inp.vram_gb if overhead_on == "vram" else m.w4_gb)
    free = inp.vram_gb - m.w4_gb - overhead
    per_tok = m.kv_bytes_per_token(kv_bytes)
    per_seq_gb = per_tok * seq_tokens / GB
    return {
        "model": m.name,
        "kv_bits": int(kv_bytes * 8),
        "kv_bytes_per_token": per_tok,
        "kv_kib_per_token": per_tok / 1024,
        "kv_gb_per_seq": per_seq_gb,
        "free_gb": free,
        "sequences": max(0, math.floor(free / per_seq_gb)) if free > 0 else 0,
    }


# --------------------------------------------------------------------------
# B2 - load and serving capacity
# --------------------------------------------------------------------------
def worst_hour(inp: Inputs, chats_per_day: float) -> dict:
    chats_h = chats_per_day * inp.evening_share / inp.evening_hours * inp.worst_hour_peak_factor
    req_s = chats_h * inp.turns_per_chat / 3600
    return {
        "chats_per_hour": chats_h,
        "requests_per_s": req_s,
        "prompt_tok_s": req_s * inp.prompt_tokens,
        "output_tok_s": req_s * inp.output_tokens,
    }


def step_time_s(m: LLM, inp: Inputs, batch: int, ctx: float, kv_bytes: float) -> float:
    """One decode step for `batch` streams: a simple roofline."""
    mem = (m.w4_gb * GB + batch * ctx * m.kv_bytes_per_token(kv_bytes)) / (m.eff_bandwidth_gbs * GB)
    compute = batch * 2 * m.params_b * 1e9 / inp.f_eff
    return max(mem, compute)


def serving(m: LLM, inp: Inputs, optimised: bool, extra_weights_gb: float = 0.0) -> dict:
    """Sustainable chats/hour on one card for model m, respecting the SLOs."""
    if optimised:
        prompt, new_prefill = inp.opt_prompt_tokens, inp.opt_prompt_tokens * (1 - inp.opt_prefix_hit)
        llm_share, kv_b = 1 - inp.deterministic_share, inp.kv_cache_bytes
    else:
        prompt, new_prefill, llm_share, kv_b = inp.prompt_tokens, inp.prompt_tokens, 1.0, 2.0

    ctx_avg = prompt + inp.output_tokens / 2
    # streams allowed by memory (sized at prompt + p95 output)
    free = inp.vram_gb * (1 - inp.runtime_overhead_frac) - m.w4_gb - extra_weights_gb
    seq_gb = (prompt + inp.p95_output_tokens) * m.kv_bytes_per_token(kv_b) / GB
    b_mem = max(0, math.floor(free / seq_gb))
    # streams allowed by latency: p95 answer must finish decoding in budget
    decode_budget = inp.full_answer_p95_s - inp.ttft_budget_s
    max_step = decode_budget / inp.p95_output_tokens
    b_lat = 0
    while b_lat < 512 and step_time_s(m, inp, b_lat + 1, ctx_avg, kv_b) <= max_step:
        b_lat += 1
    batch = min(b_mem, b_lat)
    meets_latency = batch >= 1
    single_stream_answer_s = inp.p95_output_tokens * step_time_s(m, inp, 1, ctx_avg, kv_b)

    prefill_s = new_prefill * 2 * m.params_b * 1e9 / inp.f_eff
    if batch >= 1:
        decode_s = inp.output_tokens * step_time_s(m, inp, batch, ctx_avg, kv_b) / batch
    else:  # cannot meet latency: report what batch-1 would cost anyway
        decode_s = inp.output_tokens * step_time_s(m, inp, 1, ctx_avg, kv_b)
    retrieval_s = (inp.rerank_pairs_per_turn * inp.rerank_tokens_per_pair * 2
                   * inp.encoder_params_b * 1e9 / inp.f_eff) if optimised else 0.0
    gpu_s_per_turn = llm_share * (prefill_s + decode_s) + retrieval_s
    gpu_s_per_chat = inp.turns_per_chat * gpu_s_per_turn
    # Conservative: prefill and decode take turns on the GPU (no overlap).
    cap = 3600 * inp.max_utilisation / gpu_s_per_chat if meets_latency else 0.0

    # Expected: chunked prefill. A decode step at batch B is memory-bound, so
    # the tensor cores are mostly idle; prefill chunks ride along in the same
    # step. Capacity is then the smaller of (a) decode slots and (b) compute.
    cap_overlap = 0.0
    if meets_latency:
        t = step_time_s(m, inp, batch, ctx_avg, kv_b)
        decode_turns_s = batch / t / inp.output_tokens            # LLM turns/s
        flops_llm_turn = (new_prefill + inp.output_tokens) * 2 * m.params_b * 1e9
        flops_retr_turn = retrieval_s * inp.f_eff
        flops_turn = llm_share * flops_llm_turn + flops_retr_turn
        compute_turns_s = inp.f_eff / flops_turn                   # all turns/s
        turns_s = min(decode_turns_s / llm_share, compute_turns_s) * inp.max_utilisation
        cap_overlap = turns_s * 3600 / inp.turns_per_chat
    return {
        "model": m.name, "optimised": optimised,
        "batch_mem": b_mem, "batch_latency": b_lat, "batch": batch,
        "meets_latency_slo": meets_latency,
        "p95_answer_s_at_batch1": single_stream_answer_s + inp.ttft_budget_s,
        "prefill_s_per_llm_turn": prefill_s, "decode_s_per_llm_turn": decode_s,
        "retrieval_s_per_turn": retrieval_s,
        "gpu_s_per_chat": gpu_s_per_chat,
        "gpu_s_per_chat_overlap": (3600 * inp.max_utilisation / cap_overlap) if cap_overlap else 0.0,
        "chats_per_hour_capacity": cap,
        "chats_per_hour_overlap": cap_overlap,
    }


def prefill_demand(m: LLM, inp: Inputs, chats_per_day: float) -> dict:
    wh = worst_hour(inp, chats_per_day)
    need = wh["prompt_tok_s"] * 2 * m.params_b * 1e9
    return {"needed_tflops": need / 1e12, "available_tflops": inp.f_eff / 1e12,
            "ratio": need / inp.f_eff}


# --------------------------------------------------------------------------
# B3 - Hirrx batch
# --------------------------------------------------------------------------
def hirrx(inp: Inputs, extractor: LLM) -> dict:
    f = inp.f_eff
    enc = 2 * inp.encoder_params_b * 1e9
    # LLM structured extraction, once per resume (night, batch 128, no SLO)
    prefill_tps = f / (2 * extractor.params_b * 1e9)
    b = 128
    decode_tps = b / step_time_s(extractor, inp, b, inp.resume_tokens + inp.extract_out_tokens / 2, 1.0)

    def extract_h(n: int) -> float:
        return n * (inp.resume_tokens / prefill_tps + inp.extract_out_tokens / decode_tps) / 3600

    def embed_h(n_res: int, n_jobs: int) -> float:
        return (n_res * inp.resume_tokens + n_jobs * inp.jd_tokens) * enc / f / 3600

    def rerank_h(pairs: float) -> float:
        return pairs * (inp.profile_tokens + inp.jd_summary_tokens) * enc / f / 3600

    backlog = {
        "extraction_h": extract_h(inp.backlog_resumes),
        "embedding_h": embed_h(inp.backlog_resumes, inp.open_jobs),
        "rerank_h": rerank_h(inp.open_jobs * inp.rerank_candidates_per_job),
        "explanation_h": 0.0,  # explanations are templated from score parts
    }
    backlog["total_h"] = sum(backlog.values())
    backlog["nights"] = math.ceil(backlog["total_h"] / inp.night_usable_h)
    daily_new = inp.new_resumes_week / 7
    daily_jobs = inp.new_jobs_week / 7
    nightly = {
        "extraction_h": extract_h(round(daily_new)),
        "embedding_h": embed_h(round(daily_new), round(daily_jobs)),
        "rerank_h": rerank_h(daily_new * inp.eligible_jobs_per_new_resume
                             + daily_jobs * inp.rerank_candidates_per_job),
    }
    nightly["total_h"] = sum(nightly.values())
    # what if we used the chat model (already loaded) instead of swapping
    return {"extractor": extractor.name, "prefill_tok_s": prefill_tps,
            "decode_tok_s_batch128": decode_tps, "backlog": backlog, "nightly": nightly}


# --------------------------------------------------------------------------
# F1 / F2 - money
# --------------------------------------------------------------------------
def annual_chats(inp: Inputs) -> float:
    normal_days = 365 - inp.season_days
    return (normal_days * inp.chats_normal + (inp.season_days - 1) * inp.chats_season
            + inp.chats_result_day)


def tokens_per_chat(inp: Inputs, optimised: bool) -> tuple[float, float]:
    if optimised:
        llm_turns = inp.turns_per_chat * (1 - inp.deterministic_share)
        return llm_turns * inp.opt_prompt_tokens, llm_turns * inp.output_tokens
    return inp.turns_per_chat * inp.prompt_tokens, inp.turns_per_chat * inp.output_tokens


def tco(inp: Inputs, hirrx_res: dict) -> dict:
    years = inp.months / 12
    chats_y = annual_chats(inp)
    resumes_y = inp.new_resumes_week * 52
    normal_days = 365 - inp.season_days
    load_h_y = (normal_days * inp.load_h_normal + (inp.season_days - 1) * inp.load_h_season
                + inp.load_h_result)
    load_h_y_first = load_h_y + hirrx_res["backlog"]["total_h"]  # one-off backlog
    idle_h_y = 365 * 24 - load_h_y

    def power_inr(two_gpus: bool) -> float:
        lk = inp.load_kw + (inp.second_gpu_load_kw if two_gpus else 0)
        ik = inp.idle_kw + (inp.second_gpu_idle_kw if two_gpus else 0)
        kwh = (load_h_y * lk + idle_h_y * ik) * years + hirrx_res["backlog"]["total_h"] * (lk - ik)
        return kwh * inp.pue * inp.tariff_inr_kwh

    junior_months = max(0, inp.months - inp.junior_start_month + 1)
    people = inp.my_ctc_month_inr * inp.months + inp.junior_month_inr * junior_months

    def onprem(two_gpus: bool) -> dict:
        hw = inp.workstation_inr + inp.ups_cooling_inr + (inp.second_gpu_inr if two_gpus else 0)
        risk = inp.gpu_fail_prob_3y * inp.second_gpu_inr * (2 if two_gpus else 1)
        d = {
            "hardware": hw,
            "upkeep": inp.upkeep_month_inr * inp.months,
            "power_and_cooling": power_inr(two_gpus),
            "replacement_risk": risk,
            "people": people,
        }
        d["total"] = sum(d.values())
        d["infra_only"] = d["total"] - people
        d["forward_looking_infra"] = d["infra_only"] - inp.workstation_inr  # workstation is sunk
        return d

    def cloud(optimised: bool) -> dict:
        tin, tout = tokens_per_chat(inp, optimised)
        per_chat = (tin * inp.cloud_in_inr_per_m + tout * inp.cloud_out_inr_per_m) / 1e6
        per_resume = (inp.resume_tokens * inp.cloud_in_inr_per_m
                      + inp.extract_out_tokens * inp.cloud_out_inr_per_m) / 1e6
        tokens_cost = (per_chat * chats_y * years
                       + per_resume * (resumes_y * years + inp.backlog_resumes))
        cloud_people = (inp.my_ctc_month_inr * inp.months
                        + inp.junior_month_inr * junior_months * inp.cloud_junior_share)
        return {"inr_per_chat": per_chat, "inr_per_1000_chats": per_chat * 1000,
                "inr_per_resume": per_resume, "tokens": tokens_cost,
                "people": cloud_people, "total": tokens_cost + cloud_people}

    one, two = onprem(False), onprem(True)
    c_spec, c_opt = cloud(False), cloud(True)

    # Allocation of on-prem cost between products: people 70/30, infra by GPU time.
    chat_gpu_h = load_h_y * years  # serving hours, dominated by chat
    hirrx_gpu_h = hirrx_res["backlog"]["total_h"] + hirrx_res["nightly"]["total_h"] * 365 * years
    chat_infra_share = chat_gpu_h / (chat_gpu_h + hirrx_gpu_h)

    def unit_costs(d: dict) -> dict:
        chat_cost = d["infra_only"] * chat_infra_share + people * 0.70
        res_cost = d["infra_only"] * (1 - chat_infra_share) + people * 0.30
        n_res = resumes_y * years + inp.backlog_resumes
        return {"inr_per_1000_chats": chat_cost / (chats_y * years) * 1000,
                "inr_per_resume": res_cost / n_res,
                "infra_inr_per_1000_chats": d["infra_only"] * chat_infra_share / (chats_y * years) * 1000}

    # Break-even annual chat volume: on-prem infra (fixed) vs cloud tokens (variable).
    be = {}
    for label, fixed in (("incl_workstation", one["infra_only"]),
                         ("workstation_sunk", one["forward_looking_infra"])):
        be[label] = fixed / years / c_opt["inr_per_chat"]
    return {
        "annual_chats": chats_y, "annual_resumes": resumes_y,
        "load_hours_year": load_h_y, "load_hours_year1": load_h_y_first,
        "onprem_1gpu": one, "onprem_2gpu": two,
        "cloud_as_specified": c_spec, "cloud_optimised": c_opt,
        "unit_1gpu": unit_costs(one), "unit_2gpu": unit_costs(two),
        "chat_infra_share": chat_infra_share,
        "breakeven_chats_per_year": be,
        "breakeven_chats_per_day": {k: v / 365 for k, v in be.items()},
    }


def rental(inp: Inputs, hirrx_res: dict) -> dict:
    nights = 365 - hirrx_res["backlog"]["nights"]
    hours = nights * inp.rent_hours_per_night
    sold = hours * inp.rent_occupancy
    marginal = (inp.load_kw - inp.idle_kw) * inp.pue * inp.tariff_inr_kwh
    return {"spare_hours_year": hours, "sold_hours": sold, "price_inr_h": inp.rent_price_inr_h,
            "revenue_inr": sold * inp.rent_price_inr_h,
            "marginal_power_inr_h": marginal,
            "contribution_inr": sold * (inp.rent_price_inr_h - marginal)}


# --------------------------------------------------------------------------
def run(inp: Inputs | None = None) -> dict:
    inp = inp or Inputs()
    L, XL, M, S = MODELS["L"], MODELS["XL"], MODELS["M"], MODELS["S"]
    b1 = [concurrency(m, inp, kb) for m in (L, XL) for kb in (2.0, 1.0)]
    b1_alt = [concurrency(m, inp, kb, overhead_on="weights") for m in (L, XL) for kb in (2.0, 1.0)]
    loads = {k: worst_hour(inp, v) for k, v in
             (("normal", inp.chats_normal), ("season", inp.chats_season),
              ("result_day", inp.chats_result_day))}
    serve = {f"{k}_{'opt' if o else 'spec'}": serving(MODELS[k], inp, o)
             for k in ("S", "M", "L", "XL") for o in (False, True)}
    # Production layout: M + embedder + reranker resident together.
    serve["M_opt_with_encoders"] = serving(M, inp, True, extra_weights_gb=2.4)
    prefill = {k: prefill_demand(MODELS[k], inp, inp.chats_result_day) for k in ("S", "M", "L")}
    h = hirrx(inp, S)
    h_m = hirrx(inp, M)
    m_prod = serve["M_opt_with_encoders"]
    cards = {k: {"conservative": v["chats_per_hour"] / m_prod["chats_per_hour_capacity"],
                 "expected": v["chats_per_hour"] / m_prod["chats_per_hour_overlap"]}
             for k, v in loads.items()}
    # Second-GPU trigger: the measured GPU-seconds per chat at which one card
    # stops covering the season worst hour at 75% utilisation.
    trigger = 3600 * inp.max_utilisation / loads["season"]["chats_per_hour"]
    return {
        "inputs": asdict(inp),
        "B1": b1, "B1_overhead_on_weights": b1_alt,
        "B2_load": loads, "B2_prefill_result_day": prefill, "B2_serving": serve,
        "B2_cards_needed_M": cards,
        "B4_second_gpu_trigger_gpu_s_per_chat": trigger,
        "B3": h, "B3_with_M": h_m,
        "F1": tco(inp, h), "F2": rental(inp, h),
    }


def _fmt_inr(x: float) -> str:
    """Indian digit grouping: 12,34,56,789."""
    neg, x = x < 0, round(abs(x))
    s = str(x)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return ("-" if neg else "") + "INR " + s


def report(r: dict) -> str:
    out = []
    p = out.append
    p("B1  KV cache and concurrency (3,500-token sequences, 10% of VRAM as overhead)")
    for c in r["B1"]:
        p(f"    {c['model']:<9} KV{c['kv_bits']:>2}: {c['kv_kib_per_token']:>5.0f} KiB/token, "
          f"{c['kv_gb_per_seq']:.3f} GB/seq, free {c['free_gb']:.1f} GB -> {c['sequences']} sequences")
    p("B2  Worst hour (flat inside 7-11 PM)")
    for k, v in r["B2_load"].items():
        p(f"    {k:<10} {v['chats_per_hour']:>8,.0f} chats/h  {v['requests_per_s']:6.2f} req/s  "
          f"{v['prompt_tok_s']:>9,.0f} prompt tok/s  {v['output_tok_s']:>7,.0f} out tok/s")
    for k, v in r["B2_prefill_result_day"].items():
        p(f"    result-day prefill on Model {k}: needs {v['needed_tflops']:,.0f} TFLOPS, "
          f"have ~{v['available_tflops']:.0f} -> {v['ratio']:.1f}x short")
    p("    serving capacity per card (chats/hour, at <=75% utilisation, p95 SLOs):")
    for k, v in r["B2_serving"].items():
        slo = "ok " if v["meets_latency_slo"] else "FAIL"
        p(f"    {k:<20} batch {v['batch']:>3} (mem {v['batch_mem']:>3}, lat {v['batch_latency']:>3}) "
          f"latency {slo}  {v['chats_per_hour_capacity']:>6,.0f}-{v['chats_per_hour_overlap']:>6,.0f} chats/h  "
          f"[p95 answer at batch 1: {v['p95_answer_s_at_batch1']:.1f}s]")
    p("    cards of Model M needed (conservative / expected): " + ", ".join(
        f"{k} {v['conservative']:.2f}/{v['expected']:.2f}" for k, v in r["B2_cards_needed_M"].items()))
    p(f"B4  ask for GPU #2 if measured GPU-s per chat > {r['B4_second_gpu_trigger_gpu_s_per_chat']:.2f} "
      f"(model says {r['B2_serving']['M_opt_with_encoders']['gpu_s_per_chat']:.2f} conservative, "
      f"{r['B2_serving']['M_opt_with_encoders']['gpu_s_per_chat_overlap']:.2f} expected)")
    for key in ("B3", "B3_with_M"):
        h = r[key]
        b = h["backlog"]
        p(f"B3  Hirrx backlog with {h['extractor']} as extractor: extraction {b['extraction_h']:.1f} h + "
          f"embedding {b['embedding_h']:.2f} h + rerank {b['rerank_h']:.2f} h = {b['total_h']:.1f} GPU-h "
          f"-> {b['nights']} nights; nightly new work {h['nightly']['total_h']:.2f} GPU-h")
    f = r["F1"]
    p(f"F1  3-year TCO   annual chats {f['annual_chats']:,.0f}")
    for k in ("onprem_1gpu", "onprem_2gpu"):
        d = f[k]
        p(f"    {k:<12} total {_fmt_inr(d['total'])}  (infra {_fmt_inr(d['infra_only'])}, "
          f"power+cooling {_fmt_inr(d['power_and_cooling'])})")
    for k in ("cloud_as_specified", "cloud_optimised"):
        d = f[k]
        p(f"    {k:<19} total {_fmt_inr(d['total'])}  tokens {_fmt_inr(d['tokens'])}  "
          f"{_fmt_inr(d['inr_per_1000_chats'])}/1000 chats  INR {d['inr_per_resume']:.3f}/resume")
    for k in ("unit_1gpu", "unit_2gpu"):
        u = f[k]
        p(f"    {k}: {_fmt_inr(u['inr_per_1000_chats'])}/1000 chats fully loaded "
          f"(infra only {_fmt_inr(u['infra_inr_per_1000_chats'])}), INR {u['inr_per_resume']:.2f}/resume")
    be = f["breakeven_chats_per_day"]
    p(f"    break-even vs cloud: {be['incl_workstation']:,.0f} chats/day incl. workstation, "
          f"{be['workstation_sunk']:,.0f} chats/day treating it as sunk")
    g = r["F2"]
    p(f"F2  rental: {g['spare_hours_year']:,.0f} spare h/yr, {g['sold_hours']:,.0f} sold at INR "
      f"{g['price_inr_h']:.0f}/h -> revenue {_fmt_inr(g['revenue_inr'])}, contribution "
      f"{_fmt_inr(g['contribution_inr'])}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--vram", type=float, help="GPU memory in GB (e.g. 96)")
    ap.add_argument("--result-day", type=int, help="chats on result day")
    ap.add_argument("--season", type=int, help="chats per season day")
    ap.add_argument("--tariff", type=float, help="INR per kWh")
    ap.add_argument("--cloud-in", type=float, help="INR per 1M input tokens")
    ap.add_argument("--cloud-out", type=float, help="INR per 1M output tokens")
    ap.add_argument("--ctc", type=float, help="your monthly cost to company, INR")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    over = {k: v for k, v in {
        "vram_gb": a.vram, "chats_result_day": a.result_day, "chats_season": a.season,
        "tariff_inr_kwh": a.tariff, "cloud_in_inr_per_m": a.cloud_in,
        "cloud_out_inr_per_m": a.cloud_out, "my_ctc_month_inr": a.ctc}.items() if v is not None}
    r = run(replace(Inputs(), **over))
    print(json.dumps(r, indent=2) if a.json else report(r))


if __name__ == "__main__":
    main()
