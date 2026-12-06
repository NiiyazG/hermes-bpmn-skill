---
name: bpmn-diagramming
description: Создание, проверка и экспорт BPMN 2.0 диаграмм с валидацией по официальной схеме OMG.
version: 2.0.0
author: Hermes BPMN Skill
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [BPMN, BPMN-2.0, business-process, process-modeling, diagramming, swimlane, validation, export]
    category: process-modeling
    requires_toolsets: [terminal]
---

# BPMN Diagramming

Строит BPMN 2.0 диаграмму из JSON-модели и выдаёт полный пакет: `process.bpmn`,
`process.xml`, `process.svg`, `process.pdf`, `process.png`, `process.jpg`,
`process.webp`, `process.tiff`, `process.eps`, `process.html`,
`process-model.json`, `brief-description.md`, `validation-report.txt`,
`all-formats.zip`.

Документ проверяется по **официальной схеме OMG BPMN 2.0.2**
(`schemas/BPMN20.xsd` + `Semantic.xsd`, `BPMNDI.xsd`, `DC.xsd`, `DI.xsd`), а не
«на глаз». То, что XSD не ловит — условия ветвлений, default-поток, полнота DI,
геометрия стрелок, достижимость узлов — проверяет собственный валидатор.

## When to Use

- создать BPMN 2.0 по тексту, регламенту, ТЗ, интервью, SOP;
- переделать flowchart/swimlane/Visio в BPMN;
- исправить существующую схему, не меняя остальную логику;
- проверить пулы, дорожки, шлюзы, стрелки, ветвления, возвраты;
- выдать редактируемый `.bpmn` и презентационные форматы.

## Quick Start

```bash
python scripts/check_env.py
python scripts/build_bpmn.py process-model.json --out ./bpmn-output
python tests/test_bpmn.py
```

Коды возврата `build_bpmn.py`: `0` — PASS, `1` — модель собрана, но проверки не
пройдены, `2` — модель или окружение непригодны.

## Модель процесса

Обязательные ключи: `process`, `pools`, `nodes`, `flows`.

```json
{
  "process": {"id": "order", "name": "Обработка заказа", "goal": "..."},
  "pools": [{"id": "company", "name": "Компания",
             "lanes": [{"id": "sales", "name": "Продажи"}]}],
  "nodes": [{"id": "start", "type": "startEvent", "name": "Заказ получен",
             "pool": "company", "lane": "sales"}],
  "flows": [{"id": "f1", "type": "sequence", "source": "start", "target": "task"}],
  "data_objects": [{"id": "d1", "pool": "company", "name": "Заказ", "attach_to": "task"}],
  "annotations": [{"id": "a1", "pool": "company", "text": "SLA 2 дня", "target": "task"}],
  "style": {"lane_height": 200}
}
```

**Типы узлов** (`type`):

| Группа | Значения |
| --- | --- |
| События | `startEvent`, `endEvent`, `intermediateCatchEvent`, `intermediateThrowEvent` |
| Задачи | `task`, `userTask`, `serviceTask`, `manualTask`, `scriptTask`, `businessRuleTask`, `sendTask`, `receiveTask`, `callActivity`, `subProcess` |
| Шлюзы | `exclusiveGateway`, `inclusiveGateway`, `parallelGateway`, `eventBasedGateway`, `complexGateway` |

**Определения событий** (`event`, по умолчанию `none`): `message`, `timer`,
`signal`, `error`, `terminate`, `conditional`, `escalation`. Допустимость
зависит от типа события и проверяется при сборке.

**Потоки** (`flows[].type`): `sequence` — внутри пула, `message` — только между
разными пулами. Нарушение — ошибка сборки, а не молчаливая потеря потока.

**Ветвления:** исходящая ветка расходящегося шлюза обязана иметь `condition`
(уходит в `conditionExpression`), одна ветка помечается `"is_default": true`
(уходит в атрибут `default`). Без этого схема неисполнима.

## Procedure

1. **Собери контекст:** цель, старт, успешный конец, участники, happy path,
   решения, возвраты, документы, форматы.
2. **Задай только те вопросы, которые меняют модель** (внутренний/внешний
   участник, кто решает, куда идёт возврат) — `references/intake-questions.md`.
3. **Разведи пулы и дорожки:** подразделения одной организации — пул + дорожки;
   независимый контрагент — отдельный пул и `message`-потоки.
4. **Построй JSON-модель** по `templates/process-model.schema.json`.
5. **Собери:** `python scripts/build_bpmn.py model.json --out out/`.
6. **Прочитай `validation-report.txt`.** Пока `STATUS: FAIL` — правь модель, а не
   отчёт.
7. **Проверь глазами** `process.png` или SVG: обрезанный текст, наложения,
   читаемость подписей.
8. **Выдай результат:** ZIP первым, затем основные форматы и краткое описание.

## Что проверяется автоматически

**XSD (официальная схема OMG):** порядок элементов `definitions`, `process`,
`laneSet`, `flowElement`, `artifact`, `BPMNDI`; обязательные атрибуты;
`xsi:type` в `conditionExpression`.

**Структура и DI:** у каждого узла, data object и аннотации есть `BPMNShape`;
у каждого потока — `BPMNEdge`; число waypoint совпадает с моделью;
`incoming`/`outgoing` точно соответствуют sequence flow; `flowNodeRef` дорожки
совпадает с её составом; все `id` — корректные `xsd:ID` без дублей.

**Геометрия:** концы потоков на границе элементов; вход перпендикулярно; только
горизонтальные и вертикальные сегменты; ни один поток не проходит сквозь чужой
элемент; нет наложения коллинеарных сегментов; узлы внутри своих дорожек; узлы
не перекрываются.

**Семантика:** старт и конец в каждом пуле, нет висячих узлов, все узлы
достижимы из старта и имеют путь к концу, степень шлюзов, `condition` у
ветвлений, `default` у XOR, допустимость event definition.

## Геометрия и рендер

- Раскладка слоистая: колонки по длине пути от старта, строки по дорожкам;
  дорожка растягивается под содержимое, перекрытий нет по построению.
- Маршрутизация — A* по ортогональной сетке: обход препятствий, штраф за
  поворот, за близкий параллельный коридор и за проход вдоль границы дорожки.
- Подписи потоков ставятся рядом с линией (над горизонталью, сбоку от
  вертикали) и не накрывают элементы.
- Пул и дорожки имеют полосы подписей, названия пишутся вертикально.
- Наконечники стрелок — явные полигоны: SVG `marker` теряется при конвертации в
  PDF.
- Вращение текста задаётся обёрткой `<g transform="rotate(...)">`: PyMuPDF
  молча отбрасывает `transform` на самом `<text>`, и подпись исчезает из PNG/PDF.

## Pitfalls

- **Не рисуй flowchart под видом BPMN.** Задача — глагол + объект, шлюз — вопрос.
- **Sequence flow между пулами недопустим** — только `message`.
- **Ветка шлюза без `condition`** делает схему неисполнимой; одна ветка должна
  быть `default`.
- **Порядок артефактов в `tProcess` строгий:** все `dataObject` и
  `dataObjectReference` до `textAnnotation` и `association`. Перемешивание даёт
  невалидный документ, который редакторы открывают без предупреждения.
- **`xsi:type` требует префикса:** `bpmn:tFormalExpression`, иначе XSD не
  разрешает QName.
- **Один процесс нельзя разрывать между пулами:** у каждого пула свой старт,
  иначе достижимость и путь к концу не сходятся.
- **Не заявляй «OMG XSD validated», если проверка не запускалась** — статус
  берётся только из `validation-report.txt`.
- **Структурный PASS не заменяет визуальный просмотр:** обрезанный текст и
  наложения ловятся только глазами.

## Verification

```bash
python scripts/check_env.py
python scripts/build_bpmn.py examples/simple-approval.json --out out1
python scripts/build_bpmn.py examples/two-pools-message.json --out out2
python tests/test_bpmn.py
```

Ожидается `STATUS: PASS`, `OMG BPMN 2.0.2 XSD validation: PASS`, `Errors: 0` и
11 пройденных тестов. EPS создаётся только при наличии Inkscape; отсутствие
честно указывается в отчёте.

## References

- `references/bpmn-rules.md` — правила нотации и типовые ошибки моделей.
- `references/arrow-layout-rules.md` — требования к разводке стрелок.
- `references/intake-questions.md` — вопросы до начала моделирования.
- `references/output-contract.md` — состав пакета и формат отчёта.
- `references/quality-gates.md` — критерии приёмки.
