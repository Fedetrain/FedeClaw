from __future__ import annotations

import json
from pathlib import Path
from agno.tools import Toolkit


class LocalSkillTools(Toolkit):
    """Tooling runtime per skill locali (discovery + read)."""

    def __init__(self, *, skills_root: str, **kwargs) -> None:
        self.skills_root = Path(skills_root).resolve()
        super().__init__(
            name="local_skill_tools",
            tools=[
                self.list_available_skills,
                self.get_skill_instructions,
                self.get_skill_reference,
            ],
            **kwargs,
        )

    def _skill_dir(self, skill_name: str) -> Path:
        safe_name = Path(skill_name).name
        return (self.skills_root / safe_name).resolve()

    def _guard_path(self, path: Path) -> None:
        if path != self.skills_root and self.skills_root not in path.parents:
            raise ValueError("Path skill non valido")

    def list_available_skills(self) -> str:
        """Restituisce lista skill locali disponibili con percorso SKILL.md."""
        if not self.skills_root.exists():
            return json.dumps({"skills": []})

        skills: list[dict[str, str]] = []
        for entry in sorted(self.skills_root.iterdir(), key=lambda item: item.name.lower()):
            if not entry.is_dir():
                continue
            skill_file = entry / "SKILL.md"
            if not skill_file.exists():
                continue
            skills.append(
                {
                    "name": entry.name,
                    "skill_path": str(skill_file),
                }
            )
        return json.dumps({"skills": skills}, ensure_ascii=False)

    def get_skill_instructions(self, skill_name: str) -> str:
        """Legge SKILL.md di una skill locale.

        Args:
            skill_name: Nome cartella skill (es: "pdf").
        """
        skill_dir = self._skill_dir(skill_name)
        self._guard_path(skill_dir)
        skill_file = skill_dir / "SKILL.md"
        if not skill_file.exists() or not skill_file.is_file():
            raise FileNotFoundError(f"Skill non trovata: {skill_name}")
        return skill_file.read_text(encoding="utf-8")

    def get_skill_reference(self, skill_name: str, reference_file: str) -> str:
        """Legge file di riferimento in skills/<skill>/references/.

        Args:
            skill_name: Nome cartella skill.
            reference_file: Nome file in references (es: "PDF_GUIDE.md").
        """
        skill_dir = self._skill_dir(skill_name)
        self._guard_path(skill_dir)
        reference_name = Path(reference_file).name
        reference_path = (skill_dir / "references" / reference_name).resolve()
        self._guard_path(reference_path)
        if not reference_path.exists() or not reference_path.is_file():
            raise FileNotFoundError(
                f"Reference non trovato per skill '{skill_name}': {reference_name}"
            )
        return reference_path.read_text(encoding="utf-8")
