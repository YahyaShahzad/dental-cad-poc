"""crown_design/: the 13-step crown algorithm of UC3.1 (coding architecture diagram, "pure libraries").

Not part of the POC. The classes, operations and parameters follow the UC3.1 class and sequence diagrams so the
structure is in place; every operation raises NotInPocError (the API answers 501 not_in_poc). Nothing here is
imported by the segmentation or analysis code, so the AI parity check is unaffected.

UC3.1 order (CrownDesigner.design): MarginDetector.detect -> InsertionDirectionFinder.find ->
UndercutAnalyzer.detect / blockOut -> CementGapBuilder.apply -> DimensionFitter.setBorder,
setMesiodistalWidth, setBuccolingualWidth, setCrownHeight -> CrownGenerator.generate / refine ->
ConstraintChecker.checkThickness -> ContactAdjuster.adjustContacts -> OcclusionAdjuster.adjustClearance ->
GeometryValidator.validate -> MeshRepairer.repair / isWatertight (then StlExporter in the pipeline).
"""
from ..not_in_poc import NotInPocError
from .cement_gap import CementGapBuilder
from .constraints import ConstraintChecker, GeometryValidator
from .designer import CrownDesigner
from .dimensions import DimensionFitter
from .generator import CrownGenerator
from .adjusters import ContactAdjuster, OcclusionAdjuster
from .repair import MeshRepairer

__all__ = ["NotInPocError", "CrownDesigner", "CrownGenerator", "ConstraintChecker", "CementGapBuilder",
           "DimensionFitter", "ContactAdjuster", "OcclusionAdjuster", "GeometryValidator", "MeshRepairer"]
