from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from database import get_mongo_collection
from models import Classification, DataObject, Metric


def calculate_ecology_report(
    db: Session,
    cost_per_gb_rub: float = 4.50,
    kwh_per_gb_month: float = 0.18
) -> dict[str, Any]:
    objects = db.query(DataObject).filter(DataObject.status == "active").all()
    classifications = db.query(Classification).all()
    class_map = {c.object_id: c.class_type for c in classifications}

    total_bytes = sum(o.size_bytes for o in objects)
    total_gb = total_bytes / (1024 ** 3)
    total_cnt = len(objects)

    red_bytes = sum(o.size_bytes for o in objects if class_map.get(o.id) == "redundant")
    obs_bytes = sum(o.size_bytes for o in objects if class_map.get(o.id) == "obsolete")
    triv_bytes = sum(o.size_bytes for o in objects if class_map.get(o.id) == "trivial")

    triv_cnt = sum(1 for o in objects if class_map.get(o.id) == "trivial")
    empty_meta_cnt = sum(1 for o in objects if not o.category or o.category == "Общие документы")

    denom_bytes = total_bytes if total_bytes > 0 else 1
    denom_cnt = total_cnt if total_cnt > 0 else 1

    t_red = min(1.0, red_bytes / denom_bytes)
    t_act = min(1.0, obs_bytes / denom_bytes)
    t_qual = min(1.0, 0.5 * (empty_meta_cnt / denom_cnt) + 0.5 * (triv_cnt / denom_cnt))

    # Веса по обоснованию в ПЗ: w1=0.40, w2=0.35, w3=0.25
    ti = round(0.40 * t_red + 0.35 * t_act + 0.25 * t_qual, 4)
    dei = round(max(0.0, 1.0 - ti), 4)

    rot_gb = (red_bytes + obs_bytes + triv_bytes) / (1024 ** 3)
    monthly_cost = round(total_gb * cost_per_gb_rub, 2)
    rot_monthly_cost = round(rot_gb * cost_per_gb_rub, 2)
    monthly_kwh = round(total_gb * kwh_per_gb_month, 2)
    rot_monthly_kwh = round(rot_gb * kwh_per_gb_month, 2)

    category_dist: dict[str, float] = {}
    for o in objects:
        cat = o.category or "Без категории"
        category_dist[cat] = round(category_dist.get(cat, 0.0) + o.size_bytes / (1024 ** 3), 4)

    recommendations = []
    if red_bytes > 0:
        freed = round(red_bytes / (1024 ** 3), 3)
        recommendations.append({
            "title": "Удаление подтверждённых полных дубликатов",
            "freed_gb": freed,
            "saved_rub": round(freed * cost_per_gb_rub, 2),
            "saved_kwh": round(freed * kwh_per_gb_month, 2)
        })
    if triv_bytes > 0:
        freed = round(triv_bytes / (1024 ** 3), 3)
        recommendations.append({
            "title": "Очистка тривиальных и временных файлов",
            "freed_gb": freed,
            "saved_rub": round(freed * cost_per_gb_rub, 2),
            "saved_kwh": round(freed * kwh_per_gb_month, 2)
        })
    if obs_bytes > 0:
        freed = round((obs_bytes / (1024 ** 3)) * 0.64, 3)  # сжатие в холодном архиве (коэф. 2.8)
        recommendations.append({
            "title": "Перенос устаревших документов в сжатый холодный архив",
            "freed_gb": freed,
            "saved_rub": round(freed * cost_per_gb_rub, 2),
            "saved_kwh": round(freed * kwh_per_gb_month, 2)
        })

    now = datetime.now(ZoneInfo("Europe/Moscow"))
    for grp, m_name, val in [
        ("volume", "total_gb", round(total_gb, 4)),
        ("redundancy", "t_red", round(t_red, 4)),
        ("actuality", "t_act", round(t_act, 4)),
        ("quality", "t_qual", round(t_qual, 4)),
        ("quality", "dei_index", dei),
    ]:
        db.add(Metric(metric_group=grp, metric_name=m_name, value=val, calculated_at=now))
    db.commit()

    report = {
        "calculated_at": now.isoformat(),
        "total_objects": total_cnt,
        "total_gb": round(total_gb, 4),
        "rot_gb": round(rot_gb, 4),
        "redundant_gb": round(red_bytes / (1024 ** 3), 4),
        "obsolete_gb": round(obs_bytes / (1024 ** 3), 4),
        "trivial_gb": round(triv_bytes / (1024 ** 3), 4),
        "t_red": round(t_red, 4),
        "t_act": round(t_act, 4),
        "t_qual": round(t_qual, 4),
        "ti": ti,
        "dei": dei,
        "monthly_cost_rub": monthly_cost,
        "rot_monthly_cost_rub": rot_monthly_cost,
        "monthly_kwh": monthly_kwh,
        "rot_monthly_kwh": rot_monthly_kwh,
        "category_distribution": category_dist,
        "recommendations": recommendations
    }

    mongo_col = get_mongo_collection()
    if mongo_col is not None:
        mongo_col.insert_one(dict(report))

    return report
