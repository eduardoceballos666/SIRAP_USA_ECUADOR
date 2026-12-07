# SIRAP Canadá · Canada

[Abrir el notebook en Colab](https://colab.research.google.com/github/eduardoceballos666/SIRAP_USA_ECUADOR/blob/main/notebooks/canada/sirap_backend_canada.ipynb) · [Ver el archivo en GitHub](sirap_backend_canada.ipynb)

El notebook conserva las etapas de preparación COCO, entrenamiento opcional, inferencia OpenVINO, cámara, evaluación de OCR, consulta vehicular y prueba independiente del flujo USA. Usa rutas canadienses, el lector de provincias y territorios y el registro local. El modelo inicial es la semilla 2 entrenada para USA.

Run the notebook in order. The default path works without private model credentials. Set `RUN_MODEL_DIAGNOSTICS=True` to load the shared model with the existing `SIRAP_USA_MODEL_TOKEN` (or, if that one cannot read it, `HF_TOKEN`) or verified detector/OCR directories. Set `RUN_SOFTWARE_FLOW_CHECKS=True` for synthetic API tests. For real Canadian data, provide an annotated COCO directory or a reviewed Canadian pilot as described in sections 4–5 and 20. The independent test in section 22 requires its own reference.

[Datos](../../datasets/canada/) · [Modelo](../../models/canada/) · [Resultados](../../results/canada/)
