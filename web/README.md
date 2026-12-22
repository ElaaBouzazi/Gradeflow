# GradeFlow web demo

A small Flask front-end that drives the existing CLI — the 12 graded modules are
untouched. It grades the same folder in all three modes, then shows the real
timings, the speed-up, the grades table and the raw CLI output.

```bash
pip install -r web/requirements.txt
python web/app.py          # then open http://127.0.0.1:5000
```

Endpoints: `GET /` (page), `POST /api/run` (`{"sheets": 20, "negative": 0}`),
`GET /download` (Excel of the last pipeline run), `GET /media/...` (previews).

Why a subprocess instead of importing the pipeline: each mode then runs exactly
as the CLI does, with its own interpreter state, so nothing in the web layer can
change the measured numbers.
