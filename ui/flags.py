"""Small vector flags for the language selector."""

import math

import pygame


def draw_flag(surface: pygame.Surface, rect: pygame.Rect, language: str) -> None:
    """Draw a flag without relying on emoji font support."""
    x, y, w, h = rect
    if language in ("ru", "de", "es"):
        colors = {
            "ru": ((255, 255, 255), (40, 75, 190), (210, 35, 40)),
            "de": ((20, 20, 20), (205, 25, 30), (245, 200, 30)),
            "es": ((190, 25, 35), (245, 200, 35), (190, 25, 35)),
        }[language]
        for i, color in enumerate(colors):
            top, bottom = y + h * i // 3, y + h * (i + 1) // 3
            pygame.draw.rect(surface, color, (x, top, w, bottom - top))
    elif language == "fr":
        for i, color in enumerate(((35, 70, 165), (255, 255, 255), (225, 40, 45))):
            left, right = x + w * i // 3, x + w * (i + 1) // 3
            pygame.draw.rect(surface, color, (left, y, right - left, h))
    elif language == "ja":
        pygame.draw.rect(surface, (255, 255, 255), rect)
        pygame.draw.circle(surface, (195, 25, 45), rect.center, max(2, h // 3))
    elif language == "zh":
        pygame.draw.rect(surface, (215, 25, 35), rect)
        cx, cy = x + w * 0.22, y + h * 0.32
        radius = h * 0.23
        points = []
        for i in range(10):
            angle = -math.pi / 2 + i * math.pi / 5
            r = radius if i % 2 == 0 else radius * 0.42
            points.append((round(cx + r * math.cos(angle)), round(cy + r * math.sin(angle))))
        pygame.draw.polygon(surface, (255, 225, 50), points)
        for dx, dy in ((0.42, 0.12), (0.50, 0.25), (0.50, 0.43), (0.42, 0.57)):
            pygame.draw.circle(surface, (255, 225, 50), (round(x + w * dx), round(y + h * dy)), 1)
    elif language == "en":
        pygame.draw.rect(surface, (30, 55, 120), rect)
        pygame.draw.line(surface, (255, 255, 255), rect.topleft, (rect.right - 1, rect.bottom - 1), 5)
        pygame.draw.line(surface, (255, 255, 255), (rect.right - 1, rect.top), (rect.left, rect.bottom - 1), 5)
        pygame.draw.line(surface, (190, 30, 50), rect.topleft, (rect.right - 1, rect.bottom - 1), 2)
        pygame.draw.line(surface, (190, 30, 50), (rect.right - 1, rect.top), (rect.left, rect.bottom - 1), 2)
        pygame.draw.rect(surface, (255, 255, 255), (x, y + h // 2 - 3, w, 7))
        pygame.draw.rect(surface, (255, 255, 255), (x + w // 2 - 3, y, 7, h))
        pygame.draw.rect(surface, (190, 30, 50), (x, y + h // 2 - 1, w, 3))
        pygame.draw.rect(surface, (190, 30, 50), (x + w // 2 - 1, y, 3, h))
    else:
        raise ValueError(f"Unknown flag language: {language}")
    pygame.draw.rect(surface, (150, 150, 155), rect, 1)
