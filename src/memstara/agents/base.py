"""Durable identities shared by provisioning, frozen prompts and agent calls."""


class BoardAgent:
    stage: str
    one_worker_per_skill = False

    @classmethod
    def worker_definitions(cls, skills, namespace=""):
        """Yield worker keys, durable Motoro names and skills in assignment order."""
        skills = skills or [""]
        for slot, skill in enumerate(skills if cls.one_worker_per_skill else skills[:1], 1):
            key = cls.stage if slot == 1 else f"{cls.stage}#{slot}"
            name = f"memstara-board-{cls.stage}"
            if cls.one_worker_per_skill and skill:
                name += f"-{skill}"
            if namespace:
                name += f"-{namespace}"
            yield key, (name, skill)
