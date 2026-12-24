#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared, namespace-safe XML navigation helpers used by ScoreFlow modules."""
from __future__ import annotations

from lxml import etree


def local_name(node: etree._Element) -> str:
    """Return an XML element's local name, independent of its namespace."""
    return etree.QName(node).localname


def first_child(
    node: etree._Element | None,
    name: str,
) -> etree._Element | None:
    """Return the first direct child with the requested local name."""
    if node is None:
        return None
    return next((child for child in node if local_name(child) == name), None)


def child_elements(
    node: etree._Element | None,
    name: str,
) -> list[etree._Element]:
    """Return direct children with the requested local name."""
    if node is None:
        return []
    return [child for child in node if local_name(child) == name]


def element_text(
    node: etree._Element | None,
    default: str = "",
) -> str:
    """Return stripped element text, using default only for a missing node."""
    return (node.text or "").strip() if node is not None else default


def nonempty_element_text(
    node: etree._Element | None,
    default: str = "",
) -> str:
    """Return stripped element text, using default for missing or empty nodes."""
    value = element_text(node)
    return value if value else default
