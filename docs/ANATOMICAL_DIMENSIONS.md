# Anatomical dimensions

Call `dental_ai.analysis.dimensions.measure` with the original `Arch`, the selected FDI tooth, the scan ID, the segmentation run ID, and the `raw` or `clean` label variant. Face indices and labels must have the same order. The output is JSON-serializable and includes `full_region` and `largest_component`. Both use the same frame and cervical reference. The existing tooth summary continues to provide `size_mm` for its legacy bounding-box dimensions.

## Geometry and references

| Output | Method |
| --- | --- |
| Tooth components | Faces connect by shared indexed edges. Components are ranked by triangle area, with original face order breaking ties. Zero-area triangles are flagged and excluded from calculation. Original vertices, faces and labels are preserved. |
| Anatomical axes | An SVD fit to the area-weighted centers of the dominant tooth components estimates the arch plane. A usable tooth-to-gum boundary can supply a lower-confidence plane when arch centers are sparse, nearly collinear, or poorly planar. The mesiodistal tangent uses immediate FDI neighbours projected into the plane. With one neighbour, it uses the target center and that neighbour. The buccolingual direction is perpendicular to the tangent in the plane. Its buccal sign follows the direction away from the arch interior where the centers support a sign. The occlusal sign follows the displacement from the tooth-to-gum boundary to the dominant crown or, with weaker evidence, the area-weighted face normals. Axes are unit vectors. |
| Mesiodistal and buccolingual widths | Project all vertices of the requested region onto the relevant anatomical axis. The width is the maximum minus the minimum projection. |
| Visible crown height | The cervical plane passes through the edge-length-weighted median projection of tooth-to-gum edge midpoints on the dominant component. The occlusal plane passes through the most occlusal vertex of the measured region. Height is their separation along the signed occlusogingival axis. A cervical reference above the dominant surface centroid is rejected. The highest vertex makes the full-region result sensitive to detached fragments. |
| Surface area and centroid | Sum triangle areas and take the area-weighted mean of triangle centroids. These quantities describe the segmented surface represented in the scan. |

## Units, endpoints, and quality

Pass `UnitEvidence("declared", scale, source)` for an explicit unit declaration or `UnitEvidence("verified", scale, source)` for a verified scale. `scale` is millimetres per native scan unit. The default reports native units, with squared units for area. File type and plausible scan size provide no unit confirmation. The result includes the evidence, so callers can distinguish declaration from verification.

Measurement endpoints lie on a line parallel to the axis through the dominant component's centroid. `surface_support` carries the actual extreme vertices where applicable. `endpoints`, `surface_support`, and the centroid's `native_point` use the original scan coordinates for Three.js. A displayed length in mm equals the native endpoint separation multiplied by the supplied scale.

Each metric carries its quality status, warning reason and codes, target FDI, scan and segmentation identifiers, label variant, and algorithm version. An open edge of the original scan can indicate incomplete geometry. Branching boundaries, extra loops, and nonmanifold edges flag irregular regions. A boundary with at least four turns greater than 120 degrees across at least 15% of its turns is flagged as ragged. A short cervical seam, missing neighbours, uncertain directions, low segmentation confidence, or disconnected pieces can reduce confidence. Undetectable scan omissions or label errors can still affect the results. Height is a visible crown estimate from the label boundary. Independent reference measurements are needed to assess anatomical or clinical accuracy.

## Backend integration

Use the existing analysis worker context to load the original scan and chosen raw or clean label artifact. Verify the segmentation summary's face hash against the loaded mesh before measuring. Obtain unit evidence from explicit scan metadata or a recorded calibration. Persist results keyed by scan, segmentation run, FDI, label variant, unit evidence, and algorithm version. Expose these measurements through a dedicated analysis result while leaving existing tooth summaries and analysis jobs intact.

## Tests

Run `python -m pytest ai_engine/tests` with the local AI engine and its test dependencies available. To include saved regressions, set `DENTAL_DIMENSIONS_FIXTURE_DIR` to a local directory with one subfolder per segmentation run. Each subfolder needs the original `original.stl`, `original.ply` or `original.obj`, `summary.json`, `scan-id.txt`, `labels.u8`, `labels_raw.u8`, and `confidence.f16`. The regression verifies the original face hash before using the labels.
