# -*- coding: UTF-8 -*-
"""Tiny vector helpers on plain tuples. World units are feet."""
from __future__ import division

import math

EPS = 1e-6


def vec(a, b):
    return (b[0] - a[0], b[1] - a[1], b[2] - a[2])


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def length(a):
    return math.sqrt(dot(a, a))


def distance(a, b):
    return length(sub(a, b))


def normalize(a):
    n = length(a)
    if n < EPS:
        return (0.0, 0.0, 0.0)
    return (a[0] / n, a[1] / n, a[2] / n)


def midpoint(a, b):
    return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0, (a[2] + b[2]) / 2.0)


def is_parallel(a, b, tol=0.02):
    """True when unit vectors a and b are (anti)parallel within tol."""
    return abs(abs(dot(normalize(a), normalize(b))) - 1.0) < tol


def closest_point_between_lines(p1, d1, p2, d2):
    """Point halfway between the closest points of two infinite lines.

    Used for the "center" of a fitting: where the axes of its two
    connectors would meet. Falls back to the midpoint of p1, p2 when
    the lines are parallel.
    """
    d1 = normalize(d1)
    d2 = normalize(d2)
    w0 = sub(p1, p2)
    a = dot(d1, d1)
    b = dot(d1, d2)
    c = dot(d2, d2)
    d = dot(d1, w0)
    e = dot(d2, w0)
    denom = a * c - b * b
    if abs(denom) < EPS:
        return midpoint(p1, p2)
    s = (b * e - c * d) / denom
    t = (a * e - b * d) / denom
    c1 = add(p1, scale(d1, s))
    c2 = add(p2, scale(d2, t))
    return midpoint(c1, c2)


def bbox_union(boxes):
    """boxes: iterable of (min, max). Returns (min, max) or None."""
    mn = None
    mx = None
    for box in boxes:
        if box is None:
            continue
        bmin, bmax = box
        if mn is None:
            mn = list(bmin)
            mx = list(bmax)
        else:
            for i in range(3):
                mn[i] = min(mn[i], bmin[i])
                mx[i] = max(mx[i], bmax[i])
    if mn is None:
        return None
    return (tuple(mn), tuple(mx))


def bbox_size(box):
    return sub(box[1], box[0])


def bbox_center(box):
    return midpoint(box[0], box[1])


def rect_overlap_fraction(a, b):
    """Fraction of 2D rect a (xmin, ymin, xmax, ymax) covered by rect b."""
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    area_a = max(ax1 - ax0, 0.0) * max(ay1 - ay0, 0.0)
    if area_a < EPS:
        return 0.0
    ix = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    iy = max(0.0, min(ay1, by1) - max(ay0, by0))
    return (ix * iy) / area_a


def feet_to_fraction_string(value_ft, rounding_in=1.0 / 16.0):
    """12.3 ft -> 12'-3 5/8" style string, rounded to rounding_in."""
    sign = "-" if value_ft < 0 else ""
    total_in = abs(value_ft) * 12.0
    steps = int(round(total_in / rounding_in))
    total_in = steps * rounding_in
    feet = int(total_in // 12)
    inches = total_in - feet * 12
    whole = int(math.floor(inches + 1e-9))
    frac = inches - whole
    denom = int(round(1.0 / rounding_in))
    num = int(round(frac * denom))
    if num == denom:
        whole += 1
        num = 0
    if whole == 12:
        feet += 1
        whole = 0
    if num:
        g = _gcd(num, denom)
        frac_text = " {}/{}".format(num // g, denom // g)
    else:
        frac_text = ""
    if feet:
        return '{}{}\'-{}{}"'.format(sign, feet, whole, frac_text)
    return '{}{}{}"'.format(sign, whole, frac_text)


def _gcd(a, b):
    while b:
        a, b = b, a % b
    return a
