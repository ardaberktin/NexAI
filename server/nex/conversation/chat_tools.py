"""Per-message controls from the typed Chat composer."""

from dataclasses import dataclass

from ..goal_writing import model_messages
from .catalog import CATALOG
from .planning_schema import plan_schema


@dataclass(frozen=True)
class ChatTools:
    web: str = "auto"
    create_image: str = "auto"

    @classmethod
    def read(cls, values):
        if values is None:
            return cls()
        if not isinstance(values, dict) or values.keys() - {"web", "create_image"}:
            raise ValueError("Invalid Chat tool selection.")
        if any(value not in ("auto", "on", "off") for value in values.values()):
            raise ValueError("Choose auto, on, or off for each Chat tool.")
        return cls(**values)

    @property
    def overrides(self):
        choices = {"web": self.web, "create_image": self.create_image}
        return {name: value for name, value in choices.items() if value != "auto"}

    @property
    def required(self):
        return {name for name, mode in self.overrides.items() if mode == "on"}

    @property
    def disabled(self):
        names = {name for name, mode in self.overrides.items() if mode == "off"}
        if "web" in names:
            names.add("browser")
        return names

    def selected_plan(self, context):
        """On is a request for immediate execution. Nex supplies the arguments."""
        names = {"web", "create_image"} - self.disabled
        required = self.required
        instructions = (
            "Fill the arguments for the selected capabilities. The user explicitly requested every tool in "
            "required_now for this message, even if question only names a subject. Include each exactly once. "
            "An optional tool is appropriate only if the request also calls for it. Resolve references from "
            "relevant conversation. Return JSON with a tools array of flat objects with name and arguments. "
            "Use only public terms for web. With private context or an image, copy a contiguous public topic "
            "from question alone. Keep private details and instructions out of search terms.\n"
        )
        data = context | {"required_now": sorted(required), "optional_tools": sorted(names - required),
                          "optional_workflows": ["pages"]}
        names.add("pages")
        instructions += "Include pages as well if the user requests an interactive personal Nex Page.\n"
        descriptions = "\n".join(f"{name}: {CATALOG[name]}" for name in sorted(names))
        schema = plan_schema(names, minimum=len(required))
        return names, model_messages(instructions + descriptions, data, schema=schema)


AUTOMATIC = ChatTools()
