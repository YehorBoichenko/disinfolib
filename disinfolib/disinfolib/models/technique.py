"""
Перелік технік пропаганди та дезінформації.

Класифікація базується на SemEval-2020 Task 11 та дослідженнях
Harvard Shorenstein Center, EU DisinfoLab.
"""

from enum import Enum
from dataclasses import dataclass
from typing import Dict


class PropagandaTechnique(str, Enum):
    """Техніки пропаганди та маніпуляції.

    Класифікація базується на:
    - IPA-1937 (7 класичних технік)
    - Jacques Ellul "Propaganda" (1965)
    - NATO StratCom Centre of Excellence
    - Jowett & O'Donnell "Propaganda and Persuasion" (2012)
    - SemEval-2020 Task 11
    """

    LOADED_LANGUAGE         = "loaded_language"
    NAME_CALLING            = "name_calling"
    EXAGGERATION            = "exaggeration"
    APPEAL_TO_FEAR          = "appeal_to_fear"
    APPEAL_TO_AUTHORITY     = "appeal_to_authority"
    WHATABOUTISM            = "whataboutism"
    BLACK_WHITE             = "black_white"
    FALSE_CAUSALITY         = "false_causality"
    BANDWAGON               = "bandwagon"
    SLOGANS                 = "slogans"
    DEHUMANIZATION          = "dehumanization"
    FLAG_WAVING             = "flag_waving"
    DOUBT_SEEDING           = "doubt_seeding"
    REPETITION              = "repetition"
    STATE_PROPAGANDA        = "state_propaganda"
    MANIPULATIVE_PATTERN    = "manipulative_pattern"
    EMOTIONAL_PUNCTUATION   = "emotional_punctuation"
    CAPS_ABUSE              = "caps_abuse"
    # Нові академічні техніки (IPA-1937 / Ellul / NATO StratCom)
    GLITTERING_GENERALITIES = "glittering_generalities"
    ABSOLUTE_JUDGMENT       = "absolute_judgment"
    CULT_OF_PERSONALITY     = "cult_of_personality"
    DEFEAT_EUPHEMISMS       = "defeat_euphemisms"
    SILENCING_DISSENT       = "silencing_dissent"


@dataclass(frozen=True)
class TechniqueInfo:
    code: str
    label_uk: str
    label_en: str
    description: str
    weight: float  # Вага у підрахунку score (0.5–1.5)


# Метадані для кожної техніки
TECHNIQUE_METADATA: Dict[PropagandaTechnique, TechniqueInfo] = {
    PropagandaTechnique.LOADED_LANGUAGE: TechniqueInfo(
        code="loaded_language",
        label_uk="Емоційно забарвлена мова",
        label_en="Loaded Language",
        description="Використання слів з сильним емоційним зарядом для виклику реакції замість аналізу.",
        weight=1.0,
    ),
    PropagandaTechnique.NAME_CALLING: TechniqueInfo(
        code="name_calling",
        label_uk="Навішування ярликів",
        label_en="Name Calling",
        description="Присвоєння негативних ярликів опонентам без аргументів.",
        weight=1.2,
    ),
    PropagandaTechnique.EXAGGERATION: TechniqueInfo(
        code="exaggeration",
        label_uk="Перебільшення / применшення",
        label_en="Exaggeration / Minimization",
        description="Навмисне спотворення масштабів подій — гіперболізація або применшення.",
        weight=0.9,
    ),
    PropagandaTechnique.APPEAL_TO_FEAR: TechniqueInfo(
        code="appeal_to_fear",
        label_uk="Апеляція до страху",
        label_en="Appeal to Fear",
        description="Використання страху, паніки або відчуття загрози для впливу на аудиторію.",
        weight=1.1,
    ),
    PropagandaTechnique.APPEAL_TO_AUTHORITY: TechniqueInfo(
        code="appeal_to_authority",
        label_uk="Апеляція до авторитету",
        label_en="Appeal to Authority",
        description="Посилання на авторитет без перевірки або поза межами його компетенції.",
        weight=0.8,
    ),
    PropagandaTechnique.WHATABOUTISM: TechniqueInfo(
        code="whataboutism",
        label_uk="Вотаботизм",
        label_en="Whataboutism",
        description="Відволікання уваги на проблеми опонента замість відповіді на критику.",
        weight=1.2,
    ),
    PropagandaTechnique.BLACK_WHITE: TechniqueInfo(
        code="black_white",
        label_uk="Чорно-біле мислення",
        label_en="Black-and-White Fallacy",
        description="Спрощення до двох крайніх позицій, ігнорування нюансів.",
        weight=1.0,
    ),
    PropagandaTechnique.FALSE_CAUSALITY: TechniqueInfo(
        code="false_causality",
        label_uk="Хибна причинність",
        label_en="False Causality",
        description="Встановлення хибного причинно-наслідкового зв'язку між подіями.",
        weight=1.0,
    ),
    PropagandaTechnique.BANDWAGON: TechniqueInfo(
        code="bandwagon",
        label_uk="Аргумент до більшості",
        label_en="Bandwagon",
        description="'Всі так думають' — тиск більшості замість аргументів.",
        weight=0.8,
    ),
    PropagandaTechnique.SLOGANS: TechniqueInfo(
        code="slogans",
        label_uk="Гасла та кліше",
        label_en="Slogans & Clichés",
        description="Вживання простих повторюваних фраз замість змістовних аргументів.",
        weight=0.6,
    ),
    PropagandaTechnique.DEHUMANIZATION: TechniqueInfo(
        code="dehumanization",
        label_uk="Дегуманізація",
        label_en="Dehumanization",
        description="Представлення опонентів як нелюдей, тварин або об'єктів.",
        weight=1.4,
    ),
    PropagandaTechnique.FLAG_WAVING: TechniqueInfo(
        code="flag_waving",
        label_uk="Маніпуляція патріотизмом",
        label_en="Flag Waving",
        description="Використання патріотичних символів та почуттів для виправдання будь-яких дій.",
        weight=0.9,
    ),
    PropagandaTechnique.DOUBT_SEEDING: TechniqueInfo(
        code="doubt_seeding",
        label_uk="Сіяння сумнівів",
        label_en="Doubt Seeding",
        description="Навмисне формування необґрунтованих сумнівів без доказів.",
        weight=1.0,
    ),
    PropagandaTechnique.REPETITION: TechniqueInfo(
        code="repetition",
        label_uk="Повторення",
        label_en="Repetition",
        description="Нав'язливе повторення тез для закріплення в пам'яті без аналізу.",
        weight=0.7,
    ),
    PropagandaTechnique.STATE_PROPAGANDA: TechniqueInfo(
        code="state_propaganda",
        label_uk="Державні пропагандистські штампи",
        label_en="State Propaganda Stamps",
        description="Типові кліше офіційної пропаганди: культ особистості, пусті гасла.",
        weight=1.2,
    ),
    PropagandaTechnique.MANIPULATIVE_PATTERN: TechniqueInfo(
        code="manipulative_pattern",
        label_uk="Маніпулятивні конструкції",
        label_en="Manipulative Patterns",
        description="Риторичні прийоми: псевдологіка, емоційний тиск, конспірологія.",
        weight=1.1,
    ),
    PropagandaTechnique.EMOTIONAL_PUNCTUATION: TechniqueInfo(
        code="emotional_punctuation",
        label_uk="Надмірна емоційність пунктуації",
        label_en="Emotional Punctuation",
        description="Надмірне використання знаків оклику для нагнітання емоцій.",
        weight=0.5,
    ),
    PropagandaTechnique.CAPS_ABUSE: TechniqueInfo(
        code="caps_abuse",
        label_uk="Зловживання великими літерами",
        label_en="Caps Abuse",
        description="Зловживання ВЕРХНІМ РЕГІСТРОМ для імітації крику.",
        weight=0.4,
    ),
    PropagandaTechnique.GLITTERING_GENERALITIES: TechniqueInfo(
        code="glittering_generalities",
        label_uk="Блискучі узагальнення",
        label_en="Glittering Generalities",
        description=(
            "Пусті, але емоційно позитивні абстрактні поняття без конкретного змісту: "
            "'наші цінності', 'весь цивілізований світ', 'духовна спадщина'."
        ),
        weight=0.9,
    ),
    PropagandaTechnique.ABSOLUTE_JUDGMENT: TechniqueInfo(
        code="absolute_judgment",
        label_uk="Абсолютне судження про групу",
        label_en="Absolute Group Judgment",
        description=(
            "Узагальнення, що приписує негативні або позитивні характеристики "
            "цілій нації, расі або народу без винятків: 'всі росіяни X', 'ця нація за природою'."
        ),
        weight=1.3,
    ),
    PropagandaTechnique.CULT_OF_PERSONALITY: TechniqueInfo(
        code="cult_of_personality",
        label_uk="Культ особистості",
        label_en="Cult of Personality",
        description=(
            "Возвеличення лідера як рятівника, месії чи батька нації; "
            "представлення його незамінності для виживання держави."
        ),
        weight=1.2,
    ),
    PropagandaTechnique.DEFEAT_EUPHEMISMS: TechniqueInfo(
        code="defeat_euphemisms",
        label_uk="Евфемізми поразки",
        label_en="Defeat Euphemisms",
        description=(
            "Мілітарна мова, що приховує відступи та поразки: "
            "'стратегічне перегрупування', 'жест доброї волі', 'вирівнювання лінії фронту'."
        ),
        weight=1.1,
    ),
    PropagandaTechnique.SILENCING_DISSENT: TechniqueInfo(
        code="silencing_dissent",
        label_uk="Заглушення незгоди",
        label_en="Silencing Dissent",
        description=(
            "Дискредитація критиків як зрадників, іноземних агентів або "
            "ворогів народу для придушення опозиції без контраргументів."
        ),
        weight=1.1,
    ),
}


def get_technique_label(technique: PropagandaTechnique, lang: str = "uk") -> str:
    """Повертає людську назву техніки заданою мовою."""
    info = TECHNIQUE_METADATA.get(technique)
    if not info:
        return technique.value
    return info.label_uk if lang == "uk" else info.label_en


def get_technique_from_code(code: str) -> PropagandaTechnique:
    """Повертає техніку за рядковим кодом. Повертає LOADED_LANGUAGE якщо не знайдено."""
    try:
        return PropagandaTechnique(code)
    except ValueError:
        return PropagandaTechnique.LOADED_LANGUAGE
