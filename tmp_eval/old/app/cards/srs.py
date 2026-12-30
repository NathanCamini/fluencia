"""Agendamento SM-2 com as regras e os padrões do Anki (sem FSRS)."""

import random
from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta
from enum import IntEnum

MINUTE, DAY = 60, 86_400
ROLLOVER_HOURS = 4  # o dia de estudo vira às 4h
LEARN_AHEAD = 20 * MINUTE


class Kind(IntEnum):
    """Mesmos números do Anki."""

    NEW = 0
    LEARNING = 1
    REVIEW = 2
    RELEARNING = 3


class Rating(IntEnum):
    AGAIN = 1
    HARD = 2
    GOOD = 3
    EASY = 4


@dataclass(frozen=True)
class Options:
    new_per_day: int = 20
    reviews_per_day: int = 200
    learning_steps: tuple[float, ...] = (1, 10)  # minutos
    relearning_steps: tuple[float, ...] = (10,)
    graduating_interval: int = 1  # dias
    easy_interval: int = 4
    starting_ease: float = 2.5
    easy_bonus: float = 1.3
    hard_factor: float = 1.2
    interval_factor: float = 1.0
    lapse_factor: float = 0.0
    minimum_interval: int = 1
    maximum_interval: int = 36_500
    leech_threshold: int = 8
    suspend_leeches: bool = False

    @classmethod
    def load(cls, data: dict) -> "Options":
        known = {f.name for f in fields(cls)}
        values = {k: tuple(v) if isinstance(v, list) else v for k, v in data.items() if k in known}
        return cls(**values)


@dataclass(frozen=True)
class Schedule:
    """Situação de um cartão. due: posição (novo), segundos (aprendizagem) ou dia (revisão)."""

    kind: Kind = Kind.NEW
    due: int = 0
    interval: int = 0  # dias
    ease: float = 0.0
    step: int = 0
    reps: int = 0
    lapses: int = 0

    @property
    def learning(self) -> bool:
        return self.kind in (Kind.LEARNING, Kind.RELEARNING)


@dataclass(frozen=True)
class Outcome:
    schedule: Schedule
    delay: int  # segundos até a próxima exibição, para mostrar no botão
    leech: bool = False


def study_day(now: float) -> int:
    """Número do dia de estudo, que só muda na virada das 4h."""
    return (datetime.fromtimestamp(now) - timedelta(hours=ROLLOVER_HOURS)).toordinal()


def day_start(day: int) -> float:
    return (datetime.fromordinal(day) + timedelta(hours=ROLLOVER_HOURS)).timestamp()


def _fuzz_range(interval: float, minimum: int, maximum: int) -> tuple[int, int]:
    """Variação que evita que cartões estudados juntos voltem sempre juntos."""
    delta = 0.0
    if interval >= 2.5:
        delta = 1.0
        for start, end, factor in ((2.5, 7, 0.15), (7, 20, 0.1), (20, float("inf"), 0.05)):
            delta += factor * max(0.0, min(interval, end) - start)
    low, high = (max(minimum, min(maximum, round(interval + d))) for d in (-delta, delta))
    if low == high and high > 2 and high < maximum:
        high = low + 1
    return low, high


class Scheduler:
    """Calcula o resultado de cada botão. seed mantém a previsão igual ao intervalo aplicado."""

    def __init__(self, options: Options, now: float, seed: int):
        self._options, self._now, self._seed = options, now, seed
        self._today = study_day(now)

    def outcomes(self, card: Schedule) -> dict[Rating, Outcome]:
        if card.kind is Kind.REVIEW:
            return self._review(card)
        return self._learning(card)

    # ---------- aprendizagem ----------

    def _learning(self, card: Schedule) -> dict[Rating, Outcome]:
        options = self._options
        relearning = card.kind is Kind.RELEARNING
        steps = options.relearning_steps if relearning else options.learning_steps
        card = replace(card, reps=card.reps + 1, kind=Kind.RELEARNING if relearning else Kind.LEARNING)
        good, easy = self._graduation(card, relearning)
        if not steps:
            return {Rating.AGAIN: good, Rating.HARD: good, Rating.GOOD: good, Rating.EASY: easy}

        step = min(card.step, len(steps) - 1)
        current = steps[step] * MINUTE
        if step:
            hard = current
        elif len(steps) > 1:
            hard = (current + steps[1] * MINUTE) / 2
        else:
            hard = min(current * 1.5, current + DAY)
        if step + 1 < len(steps):
            good = self._wait(replace(card, step=step + 1), steps[step + 1] * MINUTE)
        # Errar de novo ao reaprender reduz outra vez o intervalo que o cartão terá na volta.
        interval = self._lapsed_interval(card) if relearning else card.interval
        return {
            Rating.AGAIN: self._wait(replace(card, step=0, interval=interval), steps[0] * MINUTE),
            Rating.HARD: self._wait(replace(card, step=step), hard),
            Rating.GOOD: good,
            Rating.EASY: easy,
        }

    def _graduation(self, card: Schedule, relearning: bool) -> tuple[Outcome, Outcome]:
        options = self._options
        if relearning:  # volta à revisão com o intervalo definido no esquecimento
            kept = max(1, card.interval)
            return self._days(card, kept), self._days(card, kept + 1)
        card = replace(card, ease=options.starting_ease)
        good = self._fuzzed(options.graduating_interval, 1)
        return self._days(card, good), self._days(card, self._fuzzed(options.easy_interval, 1))

    def _wait(self, card: Schedule, delay: float) -> Outcome:
        due = self._now + delay
        if study_day(due) > self._today:  # passos de um dia ou mais valem a partir da virada
            due = day_start(study_day(due))
        return Outcome(replace(card, due=int(due)), int(delay))

    def _days(self, card: Schedule, interval: int) -> Outcome:
        interval = min(interval, self._options.maximum_interval)
        schedule = replace(card, kind=Kind.REVIEW, interval=interval, step=0, due=self._today + interval)
        return Outcome(schedule, interval * DAY)

    # ---------- revisão ----------

    def _review(self, card: Schedule) -> dict[Rating, Outcome]:
        options = self._options
        card = replace(card, reps=card.reps + 1)
        current = max(1, card.interval)
        late = max(0, self._today - card.due)
        ease = card.ease

        hard = self._scaled(current * options.hard_factor, current + 1 if options.hard_factor > 1 else 0)
        good = self._scaled((current + late / 2) * ease, max(hard, current) + 1)
        easy = self._scaled((current + late) * ease * options.easy_bonus, good + 1)
        return {
            Rating.AGAIN: self._lapse(card),
            Rating.HARD: self._days(replace(card, ease=max(1.3, ease - 0.15)), hard),
            Rating.GOOD: self._days(card, good),
            Rating.EASY: self._days(replace(card, ease=ease + 0.15), easy),
        }

    def _lapse(self, card: Schedule) -> Outcome:
        options = self._options
        lapses = card.lapses + 1
        interval = self._lapsed_interval(card)
        card = replace(card, lapses=lapses, interval=interval, ease=max(1.3, card.ease - 0.2), step=0)
        extra = lapses - options.leech_threshold
        leech = options.leech_threshold > 0 and extra >= 0 and extra % -(-options.leech_threshold // 2) == 0
        if options.relearning_steps:
            waiting = replace(card, kind=Kind.RELEARNING)
            outcome = self._wait(waiting, options.relearning_steps[0] * MINUTE)
        else:
            outcome = self._days(card, interval)
        return replace(outcome, leech=leech)

    def _lapsed_interval(self, card: Schedule) -> int:
        return self._fuzzed(card.interval * self._options.lapse_factor, self._options.minimum_interval)

    def _scaled(self, interval: float, minimum: int) -> int:
        return self._fuzzed(interval * self._options.interval_factor, max(1, minimum))

    def _fuzzed(self, interval: float, minimum: int) -> int:
        maximum = self._options.maximum_interval
        interval = max(minimum, min(maximum, interval))
        low, high = _fuzz_range(interval, min(minimum, maximum), maximum)
        return low + int(random.Random(self._seed).random() * (high - low + 1))


def describe_delay(seconds: int) -> str:
    """Previsão curta para os botões, como "<10 min" ou "3 dias"."""

    def number(value: float) -> str:
        return f"{value:.1f}".replace(".", ",").removesuffix(",0")

    if seconds < 3600:
        return f"<{max(1, round(seconds / MINUTE))} min"
    if seconds < DAY:
        return f"{number(seconds / 3600)} h"
    days = seconds / DAY
    if days < 30:
        return f"{round(days)} dia" + ("s" if round(days) > 1 else "")
    if days < 365:
        months = number(days / 30)
        return f"{months} " + ("mês" if months == "1" else "meses")
    years = number(days / 365)
    return f"{years} " + ("ano" if years == "1" else "anos")
