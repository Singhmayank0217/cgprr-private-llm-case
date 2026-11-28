"""Generate the synthetic Hirrx data set (30 doctor resumes, 5 jobs).

Run once; the output (resumes.json, jobs.json) is committed so results are
reproducible without running this. Everything is invented. The 'group' field
is a synthetic attribute used ONLY by the fairness audit -- the matcher never
reads it, and in production we would not collect it (see note, D2).

    python data/make_hirrx_data.py
"""
from __future__ import annotations

import json
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent
rng = random.Random(2026)

FIRST = {"F": ["Kavya", "Ananya", "Farah", "Ritika", "Sneha", "Moumita", "Lakshmi", "Priyanka",
               "Nusrat", "Deepa", "Ishita", "Tanvi", "Sangeeta", "Aparna"],
         "M": ["Arjun", "Rahul", "Imran", "Sourav", "Vikram", "Nikhil", "Pranab", "Karthik",
               "Abhishek", "Manish", "Siddharth", "Tarun", "Debashis", "Rohit", "Vivek", "Anil"]}
LAST = ["Raman", "Banerjee", "Khan", "Iyer", "Mishra", "Das", "Reddy", "Nair", "Sinha", "Ghosh",
        "Patil", "Choudhury", "Menon", "Verma", "Mukherjee", "Pillai", "Saxena", "Bose"]
# Four of these are on the pilot's "top 12" list. Names are fictional.
COLLEGES = [("Indraprastha Institute of Medical Sciences", True), ("Coromandel Medical College", True),
            ("Hooghly Riverside Medical College", True), ("Malabar Coast Medical College", True),
            ("Vindhya Medical College", False), ("Chambal Valley Medical College", False),
            ("Brahmaputra Medical College", False), ("Kaveri Delta Medical College", False),
            ("Satpura Institute of Medical Sciences", False), ("Mahanadi Medical College", False),
            ("Teesta Medical College", False), ("Godavari Institute of Medical Sciences", False)]

SPECIALTY_DOMAINS = {
    "Anaesthesiology": ["icu", "operation theatre", "emergency"],
    "General Medicine": ["medical ward", "icu", "teaching"],
    "Emergency Medicine": ["emergency", "icu"],
    "Paediatrics": ["paediatrics", "nicu", "teaching"],
    "Community Medicine": ["public health", "teaching"],
    "Critical Care": ["icu"],
    "Obstetrics and Gynaecology": ["obstetrics"],
}
DOMAIN_SKILLS = {
    "icu": ["mechanical ventilation", "central line insertion", "sepsis management", "POCUS",
            "bronchoscopy", "ECMO"],
    "operation theatre": ["general anaesthesia", "regional blocks", "airway management"],
    "emergency": ["trauma resuscitation", "ACLS", "airway management", "triage", "POCUS"],
    "medical ward": ["diabetes management", "internal medicine", "hypertension management"],
    "teaching": ["undergraduate teaching", "research", "curriculum design"],
    "paediatrics": ["vaccination", "paediatric ventilation", "growth monitoring"],
    "nicu": ["neonatal resuscitation", "NICU care", "paediatric ventilation"],
    "public health": ["epidemiology", "biostatistics", "field surveys"],
    "obstetrics": ["labour management", "caesarean section", "antenatal care"],
}
PLAN = (["Anaesthesiology"] * 7 + ["General Medicine"] * 7 + ["Emergency Medicine"] * 4
        + ["Paediatrics"] * 5 + ["Community Medicine"] * 4 + ["Critical Care"] * 2
        + ["Obstetrics and Gynaecology"])
GROUPS = ["F"] * 13 + ["M"] * 17
BREAKS = {"F": ["maternity leave", "caregiving", "illness"], "M": ["illness", "caregiving", "higher studies"]}


def ym(y: int, m: int) -> str:
    return f"{y:04d}-{m:02d}"


_used_names: set[str] = {"Dr. Kavya Raman"}


def make_resume(i: int, spec: str, group: str) -> dict:
    name = ""
    while not name or name in _used_names:
        name = f"Dr. {rng.choice(FIRST[group])} {rng.choice(LAST)}"
    _used_names.add(name)
    college, top = rng.choice(COLLEGES)
    start = rng.randint(2009, 2021)
    year, month = start, rng.randint(1, 12)
    roles, breaks = [], []
    domains = SPECIALTY_DOMAINS[spec]
    n_roles = rng.randint(2, 4)
    took_break = rng.random() < 0.35
    for r in range(n_roles):
        dur = rng.randint(14, 48)
        dom = domains[0] if r == 0 else rng.choice(domains)
        ey, em = year + (month - 1 + dur) // 12, (month - 1 + dur) % 12 + 1
        if (ey, em) > (2026, 10):
            ey, em = 2026, 10
        title = {"teaching": "Assistant Professor", "icu": "Consultant Intensivist",
                 "emergency": "Emergency Physician"}.get(dom, "Consultant")
        if r == 0:
            title = "Senior Resident"
        roles.append({"title": title, "org": f"Hospital {rng.randint(1, 40):02d}", "domain": dom,
                      "start": ym(year, month), "end": ym(ey, em)})
        year, month = ey, em
        if (year, month) >= (2026, 10):
            break
        if took_break and r == 0:
            gap = rng.randint(6, 14)
            by, bm = year + (month - 1 + gap) // 12, (month - 1 + gap) % 12 + 1
            breaks.append({"start": ym(year, month), "end": ym(by, bm), "reason": rng.choice(BREAKS[group])})
            year, month = by, bm
    skills = sorted({s for d in {r["domain"] for r in roles} for s in rng.sample(
        DOMAIN_SKILLS[d], k=min(len(DOMAIN_SKILLS[d]), rng.randint(2, 4)))})
    degree = "DM Critical Care" if spec == "Critical Care" else (
        "MS Obstetrics and Gynaecology" if spec.startswith("Obstetrics") else f"MD {spec}")
    return {
        "id": f"R{i:02d}", "name": name, "group": group, "college": college, "top_college": top,
        "degrees": ["MBBS", degree], "pg_specialty": spec, "nmc_registered": rng.random() > 0.05,
        "publications": rng.randint(0, 9) if "teaching" in domains else rng.randint(0, 3),
        "roles": roles, "career_breaks": breaks, "skills": skills,
        "summary": f"{degree} with experience in " + ", ".join(sorted({r['domain'] for r in roles}))
                   + ". Skills: " + ", ".join(skills) + ".",
    }


def incident_two_doctor() -> dict:
    """Recreates the doctor from Incident 2: 11 years of ICU work and a maternity break."""
    return {
        "id": "R07", "name": "Dr. Kavya Raman", "group": "F", "college": "Kaveri Delta Medical College",
        "top_college": False, "degrees": ["MBBS", "MD Anaesthesiology", "IDCCM"],
        "pg_specialty": "Anaesthesiology", "nmc_registered": True, "publications": 2,
        "roles": [
            {"title": "Senior Resident", "org": "Hospital 12", "domain": "icu", "start": "2013-07", "end": "2016-06"},
            {"title": "Consultant Intensivist", "org": "Hospital 03", "domain": "icu", "start": "2016-07", "end": "2019-06"},
            {"title": "Consultant Intensivist", "org": "Hospital 21", "domain": "icu", "start": "2020-07", "end": "2025-07"},
        ],
        "career_breaks": [{"start": "2019-07", "end": "2020-06", "reason": "maternity leave"}],
        "skills": ["ECMO", "POCUS", "bronchoscopy", "central line insertion", "mechanical ventilation",
                   "sepsis management"],
        "summary": "MD Anaesthesiology and IDCCM with 11 years in adult ICUs. Skills: ECMO, POCUS, "
                   "bronchoscopy, central line insertion, mechanical ventilation, sepsis management.",
    }


JOBS = [
    {"id": "J1", "title": "Consultant Intensivist", "employer": "Marina Coast Hospital, Chennai",
     "type": "clinical", "pg_required": ["Anaesthesiology", "Critical Care", "General Medicine"],
     "domains": ["icu"], "min_years": 5,
     "skills": ["mechanical ventilation", "central line insertion", "sepsis management", "POCUS",
                "bronchoscopy", "ECMO"],
     "text": "Consultant intensivist for a 40-bed adult ICU. Mechanical ventilation, sepsis, ECMO, "
             "bronchoscopy and point-of-care ultrasound. At least 5 years of ICU experience."},
    {"id": "J2", "title": "Assistant Professor, Community Medicine", "employer": "Teesta Medical College",
     "type": "faculty", "pg_required": ["Community Medicine"], "domains": ["teaching", "public health"],
     "min_years": 1, "min_teaching_years": 1, "min_publications": 0,
     "skills": ["epidemiology", "biostatistics", "field surveys", "undergraduate teaching"],
     "text": "Assistant Professor in Community Medicine. Teach epidemiology and biostatistics to MBBS "
             "students and lead field surveys."},
    {"id": "J3", "title": "Emergency Medicine Registrar", "employer": "Hooghly Trauma Centre, Kolkata",
     "type": "clinical", "pg_required": ["Emergency Medicine", "Anaesthesiology", "General Medicine"],
     "domains": ["emergency"], "min_years": 2,
     "skills": ["trauma resuscitation", "ACLS", "airway management", "triage", "POCUS"],
     "text": "Registrar for a busy emergency department. Trauma resuscitation, ACLS, airway "
             "management, triage and bedside ultrasound."},
    {"id": "J4", "title": "Consultant Paediatrician", "employer": "Sunrise Children's Hospital, Patna",
     "type": "clinical", "pg_required": ["Paediatrics"], "domains": ["paediatrics", "nicu"],
     "min_years": 3,
     "skills": ["neonatal resuscitation", "NICU care", "paediatric ventilation", "vaccination"],
     "text": "Consultant paediatrician covering the ward and a level-3 NICU. Neonatal resuscitation "
             "and paediatric ventilation."},
    {"id": "J5", "title": "Associate Professor, General Medicine", "employer": "Mahanadi Medical College",
     "type": "faculty", "pg_required": ["General Medicine"], "domains": ["teaching"], "min_years": 4,
     "min_teaching_years": 4, "min_publications": 2,
     "skills": ["internal medicine", "undergraduate teaching", "research", "diabetes management"],
     "text": "Associate Professor of General Medicine. Undergraduate teaching, research and clinical "
             "care in internal medicine and diabetes."},
]


def main() -> None:
    order = list(zip(PLAN, GROUPS))
    rng.shuffle(order)
    resumes = []
    for i, (spec, group) in enumerate(order, start=1):
        resumes.append(incident_two_doctor() if i == 7 else make_resume(i, spec, group))
    (OUT / "resumes.json").write_text(json.dumps(resumes, indent=1), encoding="utf-8")
    (OUT / "jobs.json").write_text(json.dumps(JOBS, indent=1), encoding="utf-8")
    print(f"wrote {len(resumes)} resumes and {len(JOBS)} jobs")


if __name__ == "__main__":
    main()
