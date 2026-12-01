# Datos de Canadá · Canadian datasets

`detection_coco/` contiene la plantilla y las carpetas para escenas completas. `seg_and_ocr/` se reserva para recortes canadienses con referencia de matrícula y provincia o territorio. La copia inicial incluye la estructura y la plantilla.

Use one split per source group (vehicle, recording or capture session). Keep Canadian inputs and their provenance separate from the USA reference data.

## Fotografías en Drive · Photographs in Drive

Las fotografías canadienses **no** se guardan en este repositorio (su licencia no está verificada). Viven en Drive, en `SIRAP_USA_ECUADOR/datasets/canada/`, en dos carpetas: `whole_scenes/` (escenas completas, entrada del detector y de la sección 5 del cuaderno) y `cropped_plates/` (placas recortadas, para pruebas de OCR). `image_kinds.csv` indica el tipo (`whole_scene` o `cropped_plate`) de cada archivo; la sección 4.1 de `notebooks/canada/sirap_backend_canada.ipynb` mueve a su carpeta los archivos sueltos y carga ambas carpetas, sin sobrescribir ni borrar nada. Un archivo que la tabla no lista se queda donde está: añada una fila a la tabla para clasificarlo. Si una clasificación es dudosa, corríjala en la tabla y vuelva a ejecutar la sección.

The Canadian photographs are not stored in this repository because their licences have not been verified. They live in Drive under `SIRAP_USA_ECUADOR/datasets/canada/`, in `whole_scenes/` (full scenes: the detector's input and the source of notebook section 5) and `cropped_plates/` (plates alone, for OCR checks). `image_kinds.csv` records the kind of each file (`whole_scene` or `cropped_plate`). Section 4.1 of the Canada notebook moves loose files into the folder of their kind and loads both folders; it never overwrites or deletes. A file the table does not list stays where it is: add a row to classify it. If a classification looks wrong, fix it in the table and run the section again.
