"""The Fixed Facts code check: a Resume Draft states the Portfolio's facts exactly.

Identity, contact details, employers, role titles, dates, education and years
of experience must match the Portfolio front matter. Every number and named
technology elsewhere in the draft must appear somewhere in the raw Portfolio.

A draft may write a fact another way than the Portfolio does, so values are
normalised before they are compared: `~3M` matches "3 million", `50K` matches
"50,000", `2` matches "two", and `Mar 2022` matches `2022-03`.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from hem.types import CritiqueItem, Employer, PortfolioFacts

_MONTHS = {
    name: number
    for number, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ],
        start=1,
    )
    for name in names
}
_MONTH_ABBREVIATIONS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE = re.compile(rf"\b(?P<month>{_MONTH})\.?\s+(?P<year>\d{{4}})\b", re.IGNORECASE)
_DATE_TEXT = rf"\b(?:{_MONTH})\.?\s+\d{{4}}\b"
_DATE_RANGE = re.compile(
    rf"(?P<start>{_DATE_TEXT})\s*[–—-]+\s*(?P<end>{_DATE_TEXT}|present)",
    re.IGNORECASE,
)
_NUMBER = re.compile(
    r"(?<![\w.])~?(?P<value>\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)"
    r"(?:\s?(?P<scale>million|thousand|billion|[kmb])\b)?",
    re.IGNORECASE,
)
_SCALES = {
    "k": Decimal(1_000),
    "thousand": Decimal(1_000),
    "m": Decimal(1_000_000),
    "million": Decimal(1_000_000),
    "b": Decimal(1_000_000_000),
    "billion": Decimal(1_000_000_000),
}
_NUMBER_WORDS = {
    word: Decimal(value)
    for value, word in enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
            "twenty",
        ]
    )
}
_YEARS_OF_EXPERIENCE = re.compile(
    r"(?P<years>\d+)\+?\s+years?['\u2019]?\s+(?:of\s+)?experience", re.IGNORECASE
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"https?://[^\s)\]]+")
_PHONE = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_TOKEN = re.compile(r"[A-Za-z][\w+#]*(?:['\u2019.\-/][\w+#]+)*")
_ROLE_LINE = re.compile(r"^\*\*(?P<title>[^*]+)\*\*(?P<rest>.*)$")
_NOT_TECHNOLOGIES = {"present", *_MONTHS}
INDEPENDENT_PROJECTS = "independent projects"
LOCATION_SEPARATOR = " \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} "
"""Joins the parts of a Critique item's location, after the section name."""


@dataclass(frozen=True)
class _Line:
    """One draft line, with the `##` section and `###` heading it sits under."""

    text: str
    section: str
    heading: str

    @property
    def location(self) -> str:
        excerpt = self.text.strip()
        if len(excerpt) > 80:
            excerpt = f"{excerpt[:77]}..."
        return f'{self.section or "Header"}{LOCATION_SEPARATOR}"{excerpt}"'


def check_fixed_facts(
    resume_draft: str, portfolio: str, portfolio_facts: PortfolioFacts
) -> list[CritiqueItem]:
    """Check the draft's Fixed Facts against the Portfolio.

    Args:
        resume_draft: The Resume Draft's markdown.
        portfolio: The raw Portfolio text, front matter included.
        portfolio_facts: The Portfolio's parsed front matter.

    Returns:
        One blocking Critique item per mismatched fact.
    """
    lines = list(_draft_lines(resume_draft))
    checker = _Checker(portfolio, portfolio_facts)
    for line in lines:
        checker.check_line(line)
    checker.check_contact_present(resume_draft)
    return checker.items


def _draft_lines(resume_draft: str) -> Iterator[_Line]:
    section = heading = ""
    for text in resume_draft.splitlines():
        if text.startswith("## "):
            section, heading = text[3:].strip(), ""
        elif text.startswith("### "):
            heading = text[4:].strip()
        if text.strip():
            yield _Line(text=text, section=section, heading=heading)


def _blocking(line: _Line | str, fact: str, evidence: str, fix: str) -> CritiqueItem:
    return CritiqueItem(
        severity="blocking",
        location=line.location if isinstance(line, _Line) else line,
        check=f"Fixed Facts: {fact}",
        evidence=evidence,
        fix=fix,
    )


def _year_month(match: re.Match[str]) -> str:
    return f"{match['year']}-{_MONTHS[match['month'].lower()]:02d}"


def _parse_date(text: str) -> str:
    """Return a draft date as `YYYY-MM`, or `present`."""
    match = _DATE.search(text)
    return _year_month(match) if match else "present"


def _display(year_month: str) -> str:
    if year_month == "present":
        return "Present"
    year, month = year_month.split("-")
    return f"{_MONTH_ABBREVIATIONS[int(month) - 1]} {year}"


def _numbers(text: str) -> Iterator[tuple[str, Decimal]]:
    """Yield each number in `text`, as written and as a normalised value."""
    for match in _NUMBER.finditer(text):
        try:
            value = Decimal(match["value"].replace(",", ""))
        except InvalidOperation:
            continue
        scale = match["scale"]
        if scale is not None:
            value *= _SCALES[scale.lower()]
        yield match[0], value


def _digits(text: str) -> str:
    return "".join(character for character in text if character.isdigit())


class _Checker:
    """Collects Fixed Facts Critique items line by line."""

    def __init__(self, portfolio: str, facts: PortfolioFacts) -> None:
        self.facts = facts
        self.items: list[CritiqueItem] = []
        self._portfolio = portfolio.lower()
        self._portfolio_words = re.findall(r"[a-z0-9]+", self._portfolio)
        self._portfolio_numbers = {value for _, value in _numbers(portfolio)} | {
            value
            for word, value in _NUMBER_WORDS.items()
            if word in self._portfolio_words
        }
        self._dates = {
            date
            for employer in facts.employers
            for role in employer.roles
            for date in (role.start, role.end)
        } | {education.end for education in facts.education}
        self._employers = {employer.name: employer for employer in facts.employers}

    def check_line(self, line: _Line) -> None:
        """Check one line, with the check its place in the draft calls for."""
        text = line.text
        section = line.section.lower()
        if text.startswith("# "):
            self._check_name(line)
        elif not section:
            self._check_contact(line)
        elif section == "experience" and text.startswith("### "):
            self._check_employer(line)
        elif section == "experience" and _ROLE_LINE.match(text.strip()):
            self._check_role(line)
        elif section == "education" and text.startswith("### "):
            self._check_education(line)
        elif section == "education" and line.heading and _DATE.search(text):
            self._check_education_date(line)
        else:
            self._check_free_text(line)

    def check_contact_present(self, resume_draft: str) -> None:
        """Check the draft gives an email and a phone number at all.

        A wrong one gets its own Critique item from the contact line check.
        """
        contact = self.facts.contact
        if _EMAIL.search(resume_draft) is None:
            self.items.append(
                _blocking(
                    "Header",
                    "contact details",
                    f"The Portfolio email {contact.email} is missing.",
                    f"Add {contact.email} to the contact line.",
                )
            )
        if _PHONE.search(_URL.sub("", resume_draft)) is None:
            self.items.append(
                _blocking(
                    "Header",
                    "contact details",
                    f"The Portfolio phone number {contact.phone} is missing.",
                    f"Add {contact.phone} to the contact line.",
                )
            )

    def _check_name(self, line: _Line) -> None:
        name = line.text[2:].strip()
        if name != self.facts.name:
            self.items.append(
                _blocking(
                    line,
                    "name",
                    f"The draft names the Applicant {name!r}; the Portfolio says "
                    f"{self.facts.name!r}.",
                    f"Write the name exactly as '{self.facts.name}'.",
                )
            )

    def _check_contact(self, line: _Line) -> None:
        contact = self.facts.contact
        for email in _EMAIL.findall(line.text):
            if email != contact.email:
                self.items.append(
                    _blocking(
                        line,
                        "contact details",
                        f"Email {email} is not the Portfolio email {contact.email}.",
                        f"Use {contact.email}.",
                    )
                )
        urls = {link.url for link in contact.links}
        for url in _URL.findall(line.text):
            if url not in urls:
                self.items.append(
                    _blocking(
                        line,
                        "contact details",
                        f"Link {url} is not one of the Portfolio links.",
                        f"Use only the Portfolio links: {', '.join(sorted(urls))}.",
                    )
                )
        without_links = _URL.sub("", _EMAIL.sub("", line.text))
        for phone in _PHONE.findall(without_links):
            if _digits(phone) != _digits(contact.phone):
                self.items.append(
                    _blocking(
                        line,
                        "contact details",
                        f"Phone number {phone.strip()} is not the Portfolio phone "
                        f"number {contact.phone}.",
                        f"Use {contact.phone}.",
                    )
                )
        self._check_technologies(line, without_links)

    def _employer(self, line: _Line) -> Employer | None:
        name = line.heading.split("|")[0].strip()
        return self._employers.get(name)

    def _check_employer(self, line: _Line) -> None:
        if line.heading.lower() == INDEPENDENT_PROJECTS:
            return
        name, _, location = (part.strip() for part in line.heading.partition("|"))
        employer = self._employers.get(name)
        if employer is None:
            self.items.append(
                _blocking(
                    line,
                    "employer",
                    f"{name!r} is not an employer in the Portfolio "
                    f"({', '.join(self._employers)}).",
                    "Name the employer exactly as the Portfolio does.",
                )
            )
        elif location and location != employer.location:
            self.items.append(
                _blocking(
                    line,
                    "employer",
                    f"{name} is in {employer.location!r} in the Portfolio, not "
                    f"{location!r}.",
                    f"Write '{name} | {employer.location}'.",
                )
            )

    def _check_role(self, line: _Line) -> None:
        if line.heading.lower() == INDEPENDENT_PROJECTS:
            self._check_free_text(line)
            return
        employer = self._employer(line)
        if employer is None:
            return  # The employer heading already has its own Critique item.
        match = _ROLE_LINE.match(line.text.strip())
        if match is None:
            return
        title = match["title"].strip()
        role = next((role for role in employer.roles if role.title == title), None)
        if role is None:
            titles = ", ".join(role.title for role in employer.roles)
            self.items.append(
                _blocking(
                    line,
                    "role title",
                    f"{title!r} is not a role at {employer.name} in the Portfolio "
                    f"({titles}).",
                    "Use the Portfolio role title exactly.",
                )
            )
            return
        expected = f"{_display(role.start)} – {_display(role.end)}"
        dates = _DATE_RANGE.search(match["rest"])
        if dates is None:
            self.items.append(
                _blocking(
                    line,
                    "dates",
                    f"No date range found for {title}; the Portfolio has {expected}.",
                    f"Add '{expected}'.",
                )
            )
            return
        start, end = _parse_date(dates["start"]), _parse_date(dates["end"])
        if (start, end) != (role.start, role.end):
            self.items.append(
                _blocking(
                    line,
                    "dates",
                    f"The draft dates {title} at {employer.name} "
                    f"{_display(start)} – {_display(end)}; the Portfolio has "
                    f"{expected}.",
                    f"Write '{expected}'.",
                )
            )

    def _check_education(self, line: _Line) -> None:
        degree, _, institution = (part.strip() for part in line.heading.partition("|"))
        if not any(
            education.degree == degree
            and (not institution or education.institution == institution)
            for education in self.facts.education
        ):
            known = "; ".join(
                f"{education.degree} | {education.institution}"
                for education in self.facts.education
            )
            self.items.append(
                _blocking(
                    line,
                    "education",
                    f"{line.heading!r} does not match the Portfolio education "
                    f"({known}).",
                    "Write the degree and institution exactly as the Portfolio does.",
                )
            )

    def _check_education_date(self, line: _Line) -> None:
        degree = line.heading.partition("|")[0].strip()
        education = next(
            (entry for entry in self.facts.education if entry.degree == degree), None
        )
        if education is None:
            return  # The education heading already has its own Critique item.
        for match in _DATE.finditer(line.text):
            if _year_month(match) != education.end:
                self.items.append(
                    _blocking(
                        line,
                        "dates",
                        f"The draft dates {degree} {match[0]}; the Portfolio has "
                        f"{_display(education.end)}.",
                        f"Write '{_display(education.end)}'.",
                    )
                )

    def _check_free_text(self, line: _Line) -> None:
        text = line.text
        for match in _DATE.finditer(text):
            if _year_month(match) not in self._dates:
                self.items.append(
                    _blocking(
                        line,
                        "dates",
                        f"{match[0]} is not a date in the Portfolio.",
                        "Use only the Portfolio's role and education dates.",
                    )
                )
        for match in _YEARS_OF_EXPERIENCE.finditer(text):
            if int(match["years"]) != self.facts.years_experience:
                self.items.append(
                    _blocking(
                        line,
                        "years of experience",
                        f"The draft says {match[0]!r}; the Portfolio says "
                        f"{self.facts.years_experience} years.",
                        f"Write {self.facts.years_experience} years.",
                    )
                )
        rest = _YEARS_OF_EXPERIENCE.sub("", _DATE.sub("", _URL.sub("", text)))
        for written, value in _numbers(rest):
            if value not in self._portfolio_numbers:
                self.items.append(
                    _blocking(
                        line,
                        "number",
                        f"{written.strip()} appears nowhere in the Portfolio.",
                        "Use the Portfolio's number, or remove it.",
                    )
                )
        self._check_technologies(line, rest)

    def _check_technologies(self, line: _Line, text: str) -> None:
        body = re.sub(r"^[#>*\-\s]+", "", text)
        for match in _TOKEN.finditer(body):
            token = re.sub(r"['\u2019]s$", "", match[0])
            if not self._looks_like_technology(token, body[: match.start()]):
                continue
            parts = re.split(r"[-/]", token)
            if self._in_portfolio(token) or all(
                self._in_portfolio(part) for part in parts if part
            ):
                continue
            self.items.append(
                _blocking(
                    line,
                    "named technology",
                    f"{token} appears nowhere in the Portfolio.",
                    f"Remove {token}, or name the Portfolio technology it stands for.",
                )
            )

    @staticmethod
    def _looks_like_technology(token: str, before: str) -> bool:
        """Whether a token names something, rather than starting a sentence."""
        if len(token) < 2 or token.lower() in _NOT_TECHNOLOGIES:
            return False
        if any(character.isdigit() for character in token):
            return True
        if any(character.isupper() for character in token[1:]):
            return True
        sentence_start = re.sub(r"[*_\s(]+$", "", before)
        starts_sentence = not sentence_start or sentence_start[-1] in ".!?|"
        return token[0].isupper() and not starts_sentence

    def _in_portfolio(self, token: str) -> bool:
        lowered = token.lower()
        if re.search(
            rf"(?<![a-z0-9]){re.escape(lowered)}(?![a-z0-9])", self._portfolio
        ):
            return True
        # An acronym of words the Portfolio spells out, such as MTTR for
        # "mean time to recovery".
        if token.isupper() and token.isalpha():
            size = len(token)
            words = self._portfolio_words
            return any(
                "".join(word[0] for word in words[start : start + size]) == lowered
                for start in range(len(words) - size + 1)
            )
        return False
