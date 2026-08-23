# Guida rapida python-pptx

Esempio base per creare una presentazione:

```python
from pptx import Presentation

prs = Presentation()
title_slide_layout = prs.slide_layouts[0]
slide = prs.slides.add_slide(title_slide_layout)
title = slide.shapes.title
subtitle = slide.placeholders[1]

title.text = "Hello, World!"
subtitle.text = "Generato da FedeClaw"

prs.save('test.pptx')
```

## Layout comuni:
- 0: Title Slide
- 1: Title and Content
- 2: Section Header
- 3: Two Content
- 5: Title Only
- 6: Blank
```
