"""Convert Canadian scene annotations into independent COCO splits."""
if __package__:
    from . import usa_annotations_to_coco as coco
else:  # Direct invocation from the repository root.
    import usa_annotations_to_coco as coco


def convert_annotations(images_dir, annotations_csv, output_dir, *, verify_hashes=True):
    return coco.convert_annotations(images_dir, annotations_csv, output_dir,
                                    verify_hashes=verify_hashes, country_name="Canada")


if __name__ == "__main__":
    coco.main("Canada")
