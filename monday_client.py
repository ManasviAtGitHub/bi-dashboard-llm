"""Monday.com API client (GraphQL) with pagination."""
from __future__ import annotations

import json
import urllib.request
from typing import Any


class MondayClient:
    def __init__(self, token: str, endpoint: str = "https://api.monday.com/v2") -> None:
        self.token = token
        self.endpoint = endpoint

    def graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = {"query": query}
        if variables:
            payload["variables"] = variables
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.endpoint, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", self.token)
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if "errors" in data:
            raise RuntimeError(f"Monday API errors: {data['errors']}")
        return data["data"]

    def get_board_columns(self, board_id: int) -> list[dict[str, Any]]:
        query = """
        query ($boardId: [ID!]) {
          boards (ids: $boardId) {
            id
            name
            columns { id title type }
          }
        }
        """
        data = self.graphql(query, {"boardId": [str(board_id)]})
        return data["boards"][0]["columns"]

    def get_items_page(self, board_id: int, limit: int = 100, cursor: str | None = None) -> dict[str, Any]:
        query = """
        query ($boardId: ID!, $cursor: String, $limit: Int!) {
          boards (ids: [$boardId]) {
            items_page(limit: $limit, cursor: $cursor) {
              cursor
              items {
                id
                name
                column_values {
                  id
                  text
                  value
                  type
                }
              }
            }
          }
        }
        """
        variables = {"boardId": str(board_id), "cursor": cursor, "limit": limit}
        data = self.graphql(query, variables)
        return data["boards"][0]["items_page"]

    def fetch_all_items(self, board_id: int, limit: int = 100) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            page = self.get_items_page(board_id, limit=limit, cursor=cursor)
            items.extend(page.get("items", []))
            cursor = page.get("cursor")
            if not cursor:
                break
        return items
