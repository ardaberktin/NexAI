"""Source row selection preserves relationships without asking the model to retype every cell."""

import json
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

from nex.conversation.reply import compose
from nex.conversation.sync import make_turn
from nex.conversation.tools import Evidence
from nex.conversation.web_table import row_claim, tables_in


class WebTableTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.page = {"number": 2, "title": "Kayak hire", "excerpt": (
            "Two guided routes\nRoute | Conditions | Monday | Tuesday\n"
            "Cove | Sheltered | Closed | Open\nBay | Exposed | Open | Closed")}
        self.web = Evidence([self.page], ["a", "b"], "web_lookup", web_coverage="explain_each")
        self.selection = {"table": 1, "name_column": 1, "detail_columns": [2, 3, 4],
                          "rows": [1, 2], "total": 2, "coverage": "complete",
                          "count_summary": "There are two routes with different opening days."}
        self.turn = make_turn(str(uuid4()), "mac", "How many guided routes are there?", "en", "UTC")

    async def test_model_can_show_the_original_rows_with_opposite_conditions(self):
        generate = AsyncMock(side_effect=[json.dumps(self.selection), "YES"])
        answer = await compose(self.turn, {"web": self.web}, generate)
        self.assertEqual(answer, self.selection["count_summary"] + " [2]\n"
                         "- Cove — Sheltered · Monday (Closed) · Tuesday (Open)\n"
                         "- Bay — Exposed · Monday (Open) · Tuesday (Closed)")
        selection, review = [json.loads(c.args[0][1]["content"]) for c in generate.await_args_list]
        self.assertEqual(selection["question"], self.turn.text)
        self.assertEqual(selection["tables"][0]["columns"]["2"], "Conditions")
        self.assertEqual(review["cited_pages"], [self.page])
        self.assertEqual(review["reply"], answer)

    def test_invalid_cell_selection_and_duplicate_rows_are_rejected(self):
        tables = list(tables_in([self.page]))
        for field, value in (("table", 0), ("table", False), ("rows", [1, 3]), ("rows", [2, 2]),
                             ("rows", [1, "2"]), ("rows", None), ("name_column", 8),
                             ("detail_columns", []), ("detail_columns", [1]), ("detail_columns", [4, 4])):
            with self.subTest(field=field, value=value):
                self.assertIsNone(row_claim(self.selection | {field: value}, tables))

    def test_all_and_subset_bind_to_exactly_one_table_and_validate_indices(self):
        page = self.page | {"excerpt": self.page["excerpt"] + "\nLake | Windy | Closed | Closed"}
        tables = list(tables_in([page, self.page]))
        for mode, names in (("all", ["Cove", "Bay", "Lake"]), ({"include": [3, 1]}, ["Cove", "Lake"])):
            claim = row_claim(self.selection | {"rows": mode, "total": len(names)}, tables)
            self.assertEqual([item["name"] for item in claim["items"]], names)
        for rows in ("none", "subset", {"include": [1, 1]}, {"include": [1, 4]}, {"include": [1, 2], "other": True}):
            self.assertIsNone(row_claim(self.selection | {"rows": rows}, tables))
        oversized = [(1, ["Name", "Detail"], [[str(i), "yes"] for i in range(21)])]
        choice = self.selection | {"rows": "all", "detail_columns": [2]}
        self.assertIsNone(row_claim(choice, oversized))

    async def test_irrelevant_table_can_be_declined_and_the_writer_still_uses_the_pages(self):
        claim = {"page": 2, "total": 2, "coverage": "complete", "sentence": "There are two routes.",
                 "items": [{"name": "Cove", "detail": "sheltered"}, {"name": "Bay", "detail": "exposed"}]}
        generate = AsyncMock(side_effect=[json.dumps(self.selection | {"rows": []}), json.dumps({"claims": [claim]}), "YES"])
        answer = await compose(self.turn, {"web": self.web}, generate)
        self.assertEqual(answer, "There are two routes. [2]\n- Cove — sheltered\n- Bay — exposed")

    def test_inconsistent_columns_are_not_offered(self):
        self.assertFalse(list(tables_in([{"number": 1, "excerpt": "a | b\nc | d | e\nf | g"}])))

    def test_numbered_rows_keep_their_source_identifiers_for_cross_references(self):
        table = [(2, ["#", "Route", "Conditions"], [["1", "Cove", "Sheltered"], ["2", "Bay", "As 1 at low tide"]])]
        selection = self.selection | {"name_column": 2, "detail_columns": [3]}
        self.assertEqual(row_claim(selection, table)["items"],
                         [{"name": "1. Cove", "detail": "Sheltered"}, {"name": "2. Bay", "detail": "As 1 at low tide"}])
        self.assertIsNone(row_claim(selection | {"name_column": 1}, table))
