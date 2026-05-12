"""Goal CRUD operations (sync)."""
import logging

from sqlalchemy import select, delete

from finagent.storage.database import get_session
from finagent.storage.models import Goal as GoalModel
from finagent.models.goal import Goal

log = logging.getLogger("finagent.storage")


def save_goal(goal: Goal) -> int:
    """Insert or update a goal. Returns goal id."""
    with get_session() as db:
        if goal.id:
            existing = db.execute(
                select(GoalModel).where(GoalModel.id == goal.id, GoalModel.user_id == goal.user_id)
            ).scalar_one_or_none()
            if existing:
                existing.name = goal.name
                existing.template = goal.template
                existing.target_amount = goal.target_amount
                existing.target_date = goal.target_date
                existing.linked_folios = goal.linked_folios
                existing.growth_rate = goal.growth_rate
                existing.status = goal.status
                existing.description = goal.description
                db.commit()
                return goal.id
        new_goal = GoalModel(
            user_id=goal.user_id,
            name=goal.name,
            template=goal.template,
            target_amount=goal.target_amount,
            target_date=goal.target_date,
            linked_folios=goal.linked_folios,
            growth_rate=goal.growth_rate,
            status=goal.status,
            description=goal.description
        )
        db.add(new_goal)
        db.commit()
        db.refresh(new_goal)
        return new_goal.id


def load_goals(user_id: int) -> list[Goal]:
    """Load all goals for a user."""
    with get_session() as db:
        rows = db.execute(select(GoalModel).where(GoalModel.user_id == user_id)).scalars().all()
        return [
            Goal(
                id=r.id, user_id=r.user_id, name=r.name, template=r.template,
                target_amount=r.target_amount, target_date=r.target_date,
                linked_folios=r.linked_folios or [], growth_rate=r.growth_rate,
                created_at=r.created_at.isoformat() if r.created_at else "",
                status=r.status or "active", description=r.description or ""
            )
            for r in rows
        ]


def delete_goal(goal_id: int, user_id: int) -> bool:
    """Delete a goal. Returns True if deleted."""
    with get_session() as db:
        result = db.execute(delete(GoalModel).where(GoalModel.id == goal_id, GoalModel.user_id == user_id))
        db.commit()
        return result.rowcount > 0


def clear_goals(user_id: int):
    """Clear all goals for a user."""
    with get_session() as db:
        db.execute(delete(GoalModel).where(GoalModel.user_id == user_id))
        db.commit()
