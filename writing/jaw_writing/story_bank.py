"""Story bank with provenance (phase 4).

Every story carries where it came from. A story with no source
cannot enter the bank. Only verified stories may feed a cover
letter, an interview pack, or a manual outreach draft, and the
provenance travels with the export so a reader can trace any
claim back to its source.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


class StoryError(ValueError):
    pass


@dataclass
class Story:
    title: str
    situation: str
    action: str
    result: str
    source: str  # provenance: master CV section, review, record, owner note
    verified: bool = False
    skills: tuple[str, ...] = ()
    metrics: tuple[str, ...] = ()

    def validate(self) -> None:
        if not self.title.strip() or not self.result.strip():
            raise StoryError("a story needs a title and a result")
        if not self.source.strip():
            raise StoryError(
                f"story {self.title!r} has no provenance source")
        has_number = bool(re.search(r"\d", self.result)) or bool(self.metrics)
        if has_number and not self.verified:
            raise StoryError(
                f"story {self.title!r} carries numbers but is not "
                "verified; verify it against its source first")


@dataclass
class StoryBank:
    stories: list[Story] = field(default_factory=list)

    def add(self, story: Story) -> Story:
        story.validate()
        key = re.sub(r"[^a-z0-9]+", " ", story.title.lower()).strip()
        if any(re.sub(r"[^a-z0-9]+", " ", s.title.lower()).strip() == key
               for s in self.stories):
            raise StoryError(f"duplicate story title: {story.title!r}")
        self.stories.append(story)
        return story

    def verified(self) -> list[Story]:
        return [s for s in self.stories if s.verified]

    def for_skills(self, skills: list[str], *, verified_only: bool = True
                   ) -> list[Story]:
        wanted = {s.lower() for s in skills}
        pool = self.verified() if verified_only else self.stories
        scored = [(len(wanted & {k.lower() for k in s.skills}), s)
                  for s in pool]
        return [s for score, s in sorted(scored, key=lambda x: -x[0])
                if score > 0]

    def export(self) -> list[dict]:
        """Verified stories only, provenance attached to each."""
        return [{
            "title": s.title, "situation": s.situation,
            "action": s.action, "result": s.result,
            "metrics": list(s.metrics), "skills": list(s.skills),
            "provenance": s.source,
        } for s in self.verified()]
