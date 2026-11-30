# Canadá en SIRAP · Canada in SIRAP

Elige **Canadá** en el login. La sesión, las rutas `/canada/…` y el país enviado a la API identifican el mismo perfil. El selector de provincia o territorio está disponible en reconocimiento, administración e historial.

| Componente | Comportamiento del perfil canadiense |
|---|---|
| Reconocimiento | Detector RT-DETRv2-S/OpenVINO semilla 2 entrenado en USA. Comparte los pesos del OCR de matrícula y usa un lector de nombres impresos de provincias y territorios. Los umbrales iniciales son 0,70 y 0,94. |
| Identidad | `CA:ON:DEMO123` identifica la matrícula ficticia `DEMO123` emitida en Ontario. El prefijo del país separa la lista y el historial incluso si otro país emite la misma matrícula. |
| Listas y consultas | El API usa el registro local canadiense. La consulta de detalles de USA y la consulta de Ecuador corresponden a sus propios perfiles. |
| Acceso | La cámara puede confirmar dos cuadros distintos dentro de 7,5 s. La configuración inicial desactiva la apertura automática en Canadá. La revisión manual y el registro quedan disponibles. |
| Despliegue | El Space existente compila la interfaz y recibe la configuración, API, lector de jurisdicción y manifiesto de Canadá. La semilla 2 usa el mismo repositorio privado y secreto ya configurados. |
| Métricas | Todavía no hay mediciones sobre placas canadienses. Los resultados históricos de USA están identificados como referencia. |

The Canadian profile uses the issuing province or territory plus the serial for registration, access lists and reporting. The current baseline is the verified USA-trained detector. Use the Canadian notebook and independent Canadian references to evaluate it. Country-specific configuration and resource paths are listed below.

[Configuración](../config/countries/canada.yaml) · [Notebook](../notebooks/canada/) · [Datos](../datasets/canada/) · [Modelos](../models/canada/) · [Evaluación](../evaluation/canada/) · [Resultados](../results/canada/)

[Canada Post province and territory codes](https://www.canadapost-postescanada.ca/cpc/en/support/articles/addressing-guidelines/symbols-and-abbreviations.page)

[Login de Canadá](manual/screenshots/es/30_login_canada.png) · [Lectura de demostración con dos cuadros](manual/screenshots/es/33_canada_confirmed.png) · [Historial](manual/screenshots/es/34_canada_history.png)
