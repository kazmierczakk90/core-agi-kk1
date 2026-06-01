# Faza 11.7: Ekspozycja Wnioskowania Strategicznego (Deep Reasoning UI)

## Cel
System musi "tlumaczyc sie" ze swoich decyzji — operator widzi wnioski, nie tylko liczby.

## Zadania

### 1. Backend — Rozszerzenie six_criteria o reasoning
Zamienic płaski:
```python
six_criteria = {"leverage": 0.25, "monopoly": 0.20, ...}
```
Na strukturalny:
```python
six_criteria = {
    "leverage": {"value": 0.25, "reasoning": "Projekt wymaga manualnej pracy, brak mnoznika technologicznego"},
    "monopoly": {"value": 0.20, "reasoning": "..."},
    ...
}
```
Funkcja `_generate_6d_reasoning(classification, intent, fuko)` generuje uzasadnienia.

### 2. Backend — Decision Trees + Emotional Memories
Dodac do strategic_analysis:
```python
"decision_trees": {
    "decision_context": "...",
    "available_paths": ["path_a", "path_b", "path_c"],
    "selected_path": "path_a",
    "impact_score": 0.87,
    "cognitive_style": "guardian",
    "emotional_state": {"confidence": 0.92, "stress": 0.15, "focus": 0.88}
}
```

### 3. Frontend terminal.js — Reasoning w 6D
Zmienic renderAnalysisSections — sekcja 6D ma format:
```
Dzwignia 25%
  [Wniosek: Projekt wymaga manualnej pracy, brak mnoznika technologicznego]
Monopol 20%
  [Wniosek: ...]
```

### 4. Frontend index.html — Deep Reasoning w Decision Stream
Rozszerzyc expandable detail o:
- Pełny decision_context
- available_paths (z zaznaczeniem selected)
- impact_score
- cognitive_style
- emotional_state (confidence, stress, focus)

## Podzial
- Backend_DRR: api_server.py (append)
- Frontend_DRR: terminal.js + index.html (edit)
