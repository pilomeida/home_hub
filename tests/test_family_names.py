"""PLAN step 14b: the Hub knows the family again. Done when: on a made-up Hub merged like the live one (each family
member's short record joined into their full-name record), the family is four people, "Pedro Almeida" is Pedro, and
the repair migration marks the family again where an earlier merge dropped the mark."""

import importlib.util
from pathlib import Path

from sqlalchemy import text

from app.models.subject import Subject, SubjectKind
from app.services import subjects
from app.services.category_classifier import _match, checked_guess
from app.services.household import family, family_name

FULL = ["Pedro Nuno dos Santos Almeida", "RUTE ALEXANDRA DA SILVA CORREIA", "Matias Correia de Almeida",
        "Vicente Correia de Almeida"]


def _people(session, household_marked_on_full=False):
    out = []
    for full in FULL:
        long = Subject(kind=SubjectKind.PERSON, name=full, match_key=full.lower(), household=household_marked_on_full)
        short = Subject(kind=SubjectKind.PERSON, name=full.split()[0].title(), match_key=full.split()[0].lower(),
                        household=True)
        session.add_all([long, short])
        session.flush()
        out.append((long, short))
    return out


def test_done_when_a_merge_keeps_the_family_and_pedro_almeida_is_pedro(session):
    for long, short in _people(session):
        subjects.merge(session, short.id, long.id)              # the fuller name is kept, as a person's "same" does
    session.commit()
    assert sorted(s.name for s in family(session)) == sorted(FULL)
    assert family_name(session, "Pedro Almeida") == "Pedro Nuno dos Santos Almeida"
    assert family_name(session, "Rute Correia") == "RUTE ALEXANDRA DA SILVA CORREIA"
    guess = checked_guess({"who": "Pedro Almeida", "items": [], "tags": []}, [s.name for s in family(session)], [])
    assert guess["who_is_family"] is True and guess["who"] == "Pedro Nuno dos Santos Almeida"


def test_the_migration_marks_the_family_again_where_a_merge_dropped_it(session):
    for long, short in _people(session):
        short.merged_into_id = long.id                          # as the live Hub was: merged, mark lost
        session.add(short)
    session.commit()
    assert family(session) == []
    path = Path(__file__).resolve().parent.parent / "alembic/versions/d2e6a9c4f017_household_survives_merge.py"
    spec = importlib.util.spec_from_file_location("household_fix", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.op = type("Op", (), {"execute": staticmethod(lambda sql: session.exec(text(sql)))})
    module.upgrade()
    session.commit()
    session.expire_all()
    assert sorted(s.name for s in family(session)) == sorted(FULL)


def test_a_name_that_could_be_two_people_is_neither():
    assert _match("Almeida", FULL) is None                       # no first name: not a match
    assert _match("Matias Almeida", FULL) == "Matias Correia de Almeida"
    assert _match("Correia de Almeida", ["Matias Correia de Almeida", "Vicente Correia de Almeida"]) is None
    assert _match("Pedro", ["Pedro Nuno dos Santos Almeida", "Pedro Correia"]) is None
    assert _match("Pedro Almeida", ["Pedro"]) == "Pedro"
    assert _match("Kitchen", ["Kitchen", "Living room"]) == "Kitchen"
    assert _match("Bedroom", ["Kitchen", "Living room"]) is None
