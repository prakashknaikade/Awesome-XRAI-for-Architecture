"""The tag taxonomy: the single source of truth for tags and categories.

This used to exist in four places -- filters.js MASTER_TAG_ORDER, the editor's
tag picker, helper.py HIGHLIGHTED_TAGS, and implicitly whatever tags the YAML
happened to contain. They had drifted: the editor offered "AR/VR/interfaces"
while every paper and the site used "AR/VR interfaces", so picking it in the
editor produced an entry that CI rejected.

Everything now derives from here: the site's tag ordering, the editor's picker,
the highlight styling, and the validator's allowed vocabulary.
"""

# Primary categories, in the order they appear in the category dropdown.
#
# These are the six themes of the survey paper (sections 2-7). Real estate
# valuation used to be a seventh category here; the paper treats it as a
# sub-theme of HCI-HBI (section 7.3), so its papers now sit under that theme
# and stay findable through the 'AI-Powered Real Estate Valuation' tag group.
PRIMARY_CATEGORIES = [
    'AI-Driven Design and Generative Architecture',
    'Reality Capture and Digital Twins',
    'Computational BIM and Intelligent Operations',
    'Heritage Conservation and Cultural Preservation',
    'Sustainability and Environmental Performance',
    'Human-Computer Interaction and Human-Building Interaction',
]

# Ordered (group label -> tags). The group label is itself a valid tag and is
# rendered highlighted, both as a filter pill and on the cards.
TAG_GROUPS: list[tuple[str, list[str]]] = [
    ('Generative Design and Design Space Exploration', [
        'geometry generation',
        'Form Finding',
        'design automation',
        'GANs',
        'VAE',
        'diffusion models',
        'RL',
        'world models',
        'procedural modeling',
        'text-to-3D',
        'image-to-3D',
        'conditional generation',
        'design space optimization',
        'multi-objective optimization',
        'search-based design',
    ]),
    ('Parametric, Computational and Algorithmic Design', [
        'rule-based modeling',
        'structural optimization',
        'Grasshopper',
        'Rhino',
        'Houdini',
    ]),
    ('Performance-Driven Design', [
        'energy modeling',
        'energy optimization',
        'thermal simulation',
        'daylight optimization',
        'acoustics',
        'structural efficiency',
        'AI performance feedback',
        'environmental simulation',
        'multi-criteria optimization',
    ]),
    ('3D Reconstruction', [
        'point clouds',
        'LiDAR',
        'photogrammetry',
        'SLAM',
        'NeRF',
        '3DGS',
        'SfM',
        'indoor scene reconstruction',
        'outdoor scene reconstruction',
        'scene understanding',
        'scene editing',
        'scene interaction',
    ]),
    ('Floor Plan Reconstruction and Parametrization', [
        'digital twins',
        'BIM',
        'parametric BIM',
        'mesh-to-BIM',
        'scan-to-BIM',
        'point-cloud-to-plan',
        'image-to-plan',
        '2D floor plan',
        '3D floor plan',
        'layout recovery',
        'room segmentation',
        'object detection',
        'semantic segmentation',
        'structural element detection',
        'Revit automation',
    ]),
    ('Predictive Analytics and Performance Optimization', [
        'predictive analytics',
        'building energy forecasting',
        'time-series analysis',
        'anomaly detection',
    ]),
    ('Quality Control and Validation', [
        'BIM validation',
        'model checking',
        'clash detection',
        'data quality',
        'geometric validation',
        'automated compliance checking',
        'QA/QC in BIM',
    ]),
    ('Digital Documentation and Archiving', [
        'heritage digitization',
        'digital archives',
        '3D scanning',
        'Heritage BIM',
        'documentation workflows',
    ]),
    ('Predictive Conservation and Risk Assessment', [
        'conservation AI',
        'risk assessment',
        'risk modeling',
        'structural health monitoring',
        'predictive maintenance',
        'damage detection',
        'material degradation prediction',
    ]),
    ('Virtual Reality Experiences and Education', [
        'cultural heritage VR',
        'museum VR',
        'AR cultural experiences',
        'heritage XR visualization',
        'immersive education',
        'XR storytelling',
    ]),
    ('AI for Energy Performance Optimization', [
        'building energy simulation',
        'AI HVAC optimization',
        'energy-efficient design',
        'smart grids',
    ]),
    ('Sustainable Buildings', [
        'lifecycle assessment',
        'sustainable materials',
        'embodied carbon',
        'material simulation',
        'AI material selection',
        'circular economy',
        'material passports',
        'sustainable construction',
        'sustainable disassembly',
    ]),
    ('Smart Building Systems and IoT Integration', [
        'intelligent environments',
        'AI building automation',
        'adaptive control',
        'real-time monitoring',
        'human-centric IoT',
        'sensor data integration',
        'building performance dashboard',
        'big data in buildings',
        'blockchain for AEC',
        'data templates for circularity',
    ]),
    ('AI-Powered Real Estate Valuation', [
        'predictive pricing',
        'ML for sustainable real estate',
        'AI in asset management',
        'real estate analytics',
        'predictive investment',
        'asset performance',
    ]),
    ('Virtual Property Tours and Marketing', [
        'XR immersive walkthroughs',
        'real estate visualization',
        'virtual staging',
    ]),
    ('XRAI for AEC', [
        'immersive design',
        'collaborative VR co-design',
        'XR design review',
        'XRAI inclusive design',
        'XRAI automated accessibility',
        'AR/VR/XR visualization',
        'Interactive Visualization',
        'AR/VR interfaces',
        'VR dashboards',
        'adaptive environments',
        'metaverse for AEC',
        'Unity',
        'Unreal Engine',
    ]),
    ('Occupant Behavior Analysis and Spatial Optimization', [
        'HCI-HBI',
        'occupant behavior',
        'spatial analytics',
        'movement analysis',
        'space utilization',
        'sensor-driven design',
        'AI occupancy modeling',
        'behavior modeling',
    ]),
    ('Cross-Modal Intelligence and Multimodal Integration', [
        'Vision-Language Models for AEC',
        'LLMs for AEC',
        'Multimodal Design Assistance',
        'Context-Aware Spatial Intelligence',
        'Agent-based Modeling',
    ]),
    ('General Classifications', [
        'Review Paper', 'Dataset', 'Case Study', 'Tool/Library',
    ]),
]

# Headings that only organise the picker. Unlike every other group label these
# are not tags themselves -- no paper is tagged "General Classifications" -- so
# they are kept out of the tag order and out of the allowed vocabulary.
DISPLAY_ONLY_GROUPS = {'General Classifications'}

# Tags shown highlighted despite not being a group label. These four are
# top-level classifications and were their own groups until they were gathered
# under one heading; they should still stand out on the cards and filter bar.
EXTRA_HIGHLIGHTED = {'Review Paper', 'Dataset', 'Case Study', 'Tool/Library'}

# Group labels double as high-level tags and are shown highlighted.
HIGHLIGHTED_TAGS = (
    {label for label, _ in TAG_GROUPS} - DISPLAY_ONLY_GROUPS
) | EXTRA_HIGHLIGHTED

# Flat, ordered: group label followed by its tags. Drives the tag bar order.
MASTER_TAG_ORDER = [
    tag
    for label, tags in TAG_GROUPS
    for tag in ([] if label in DISPLAY_ONLY_GROUPS else [label]) + list(tags)
]

# Everything a paper is allowed to be tagged with.
ALL_TAGS = set(MASTER_TAG_ORDER)


# --------------------------------------------------------------------------
# Sub-themes: the survey's fifteen sub-sections (2.1 - 7.3)
# --------------------------------------------------------------------------
#
# Each paper names one or more sub-themes. A sub-theme may belong to a theme
# other than the paper's primary_category: a floor-plan generation paper is
# "AI-Driven Design" but also speaks to 3.2.
#
# Flags are the survey's contextual flags (Appendix A.1):
#   high-leverage, urgent-priority, uncertain-impact, hci-hbi-needed (↓),
#   hci-hbi-evaluated (↑)
SUBTHEMES: list[dict] = [
    {"section": "2.1", "name": "Generative Design and Design Space Exploration",
     "theme": PRIMARY_CATEGORIES[0], "flags": ["high-leverage", "uncertain-impact", "hci-hbi-evaluated"]},
    {"section": "2.2", "name": "Parametric, Computational and Algorithmic Design",
     "theme": PRIMARY_CATEGORIES[0], "flags": ["high-leverage", "uncertain-impact", "hci-hbi-needed"]},
    {"section": "2.3", "name": "Environmental Performance-driven Design",
     "theme": PRIMARY_CATEGORIES[0], "flags": ["high-leverage", "urgent-priority", "hci-hbi-needed"]},
    {"section": "3.1", "name": "Geometric 3D Reconstruction",
     "theme": PRIMARY_CATEGORIES[1], "flags": ["high-leverage", "hci-hbi-evaluated"]},
    {"section": "3.2", "name": "Floorplan Reconstruction and Parameterization",
     "theme": PRIMARY_CATEGORIES[1], "flags": ["high-leverage", "hci-hbi-needed"]},
    {"section": "4.1", "name": "Predictive Analytics and Performance Optimization",
     "theme": PRIMARY_CATEGORIES[2], "flags": ["high-leverage", "urgent-priority", "hci-hbi-needed"]},
    {"section": "4.2", "name": "Quality Control and Validation",
     "theme": PRIMARY_CATEGORIES[2], "flags": ["high-leverage", "urgent-priority", "hci-hbi-needed"]},
    {"section": "5.1", "name": "Digital Documentation and Archiving",
     "theme": PRIMARY_CATEGORIES[3], "flags": ["high-leverage", "urgent-priority", "hci-hbi-needed"]},
    {"section": "5.2", "name": "Predictive Conservation and Risk Assessment",
     "theme": PRIMARY_CATEGORIES[3], "flags": ["high-leverage", "urgent-priority", "hci-hbi-needed"]},
    {"section": "5.3", "name": "Virtual Reality Experiences and Education",
     "theme": PRIMARY_CATEGORIES[3], "flags": ["high-leverage", "hci-hbi-evaluated"]},
    {"section": "6.1", "name": "XRAI for Sustainable and Circular Built Environment",
     "theme": PRIMARY_CATEGORIES[4], "flags": ["high-leverage", "urgent-priority", "hci-hbi-needed"]},
    {"section": "6.2", "name": "Smart Building Systems and IoT Integration",
     "theme": PRIMARY_CATEGORIES[4], "flags": ["high-leverage", "urgent-priority", "hci-hbi-needed"]},
    {"section": "7.1", "name": "XRAI for Collaborative and Inclusive AEC Workflows",
     "theme": PRIMARY_CATEGORIES[5], "flags": ["high-leverage", "urgent-priority", "hci-hbi-needed"]},
    {"section": "7.2", "name": "Occupant Behavior Analysis and Space Optimization",
     "theme": PRIMARY_CATEGORIES[5], "flags": ["high-leverage", "urgent-priority", "hci-hbi-needed"]},
    {"section": "7.3", "name": "Experience-Centered Sustainable Real Estate Valuation and Economics",
     "theme": PRIMARY_CATEGORIES[5], "flags": ["high-leverage", "urgent-priority", "hci-hbi-needed"]},
]
SUBTHEME_NAMES = [s["name"] for s in SUBTHEMES]
SUBTHEME_THEME = {s["name"]: s["theme"] for s in SUBTHEMES}

# Which tag group stands for which sub-theme. Used to fill in sub-themes for
# entries that only carry tags. 'Cross-Modal Intelligence and Multimodal
# Integration' is a family of methods that cuts across every sub-theme, and
# 'General Classifications' is the paper type, so neither maps to one.
GROUP_SUBTHEME = {
    'Generative Design and Design Space Exploration': "Generative Design and Design Space Exploration",
    'Parametric, Computational and Algorithmic Design': "Parametric, Computational and Algorithmic Design",
    'Performance-Driven Design': "Environmental Performance-driven Design",
    '3D Reconstruction': "Geometric 3D Reconstruction",
    'Floor Plan Reconstruction and Parametrization': "Floorplan Reconstruction and Parameterization",
    'Predictive Analytics and Performance Optimization': "Predictive Analytics and Performance Optimization",
    # HVAC control and energy forecasting are discussed in 4.1.
    'AI for Energy Performance Optimization': "Predictive Analytics and Performance Optimization",
    'Quality Control and Validation': "Quality Control and Validation",
    'Digital Documentation and Archiving': "Digital Documentation and Archiving",
    'Predictive Conservation and Risk Assessment': "Predictive Conservation and Risk Assessment",
    'Virtual Reality Experiences and Education': "Virtual Reality Experiences and Education",
    'Sustainable Buildings': "XRAI for Sustainable and Circular Built Environment",
    'Smart Building Systems and IoT Integration': "Smart Building Systems and IoT Integration",
    'XRAI for AEC': "XRAI for Collaborative and Inclusive AEC Workflows",
    'Occupant Behavior Analysis and Spatial Optimization': "Occupant Behavior Analysis and Space Optimization",
    'AI-Powered Real Estate Valuation': "Experience-Centered Sustainable Real Estate Valuation and Economics",
    'Virtual Property Tours and Marketing': "Experience-Centered Sustainable Real Estate Valuation and Economics",
}

# --------------------------------------------------------------------------
# Paper type: what kind of work an entry is. Exactly one per entry.
# --------------------------------------------------------------------------
PAPER_TYPES = ['research', 'review', 'dataset', 'tool', 'case-study']

# The four classification tags, in the order that decides an entry carrying
# several of them: a review of case studies is a review.
_TYPE_FROM_TAG = [('Review Paper', 'review'), ('Dataset', 'dataset'),
                  ('Tool/Library', 'tool'), ('Case Study', 'case-study')]

# --------------------------------------------------------------------------
# Facets: optional, set by a person (the editor can suggest them)
# --------------------------------------------------------------------------
# Which XR modality a paper uses. 'none' says so explicitly; an absent field
# means nobody has looked yet.
XR_MODALITIES = ['VR', 'AR', 'MR', 'none']

# Building lifecycle phases the paper addresses, as the survey frames them
# ("spanning the entire building lifecycle").
LIFECYCLE_PHASES = ['design', 'construction', 'operation', 'renovation', 'end-of-life']

_GROUP_OF = {}
for _label, _tags in TAG_GROUPS:
    _GROUP_OF.setdefault(_label, _label)
    for _tag in _tags:
        _GROUP_OF.setdefault(_tag, _label)


def derive_subthemes(tags, primary_category=None) -> list[str]:
    """Sub-themes implied by an entry's tags, in survey order.

    A group label tag ('3D Reconstruction') names its sub-theme outright. A
    finer tag ('point clouds') only counts towards a sub-theme of the entry's
    own theme, because fine tags are shared across groups ('BIM' and 'digital
    twins' sit under floor-plan reconstruction but appear everywhere). If that
    leaves nothing, any tag's group is used.
    """
    tags = list(tags or [])
    labelled = {GROUP_SUBTHEME[t] for t in tags if t in GROUP_SUBTHEME}
    implied = {GROUP_SUBTHEME[_GROUP_OF[t]] for t in tags if _GROUP_OF.get(t) in GROUP_SUBTHEME}
    chosen = labelled | {s for s in implied if SUBTHEME_THEME[s] == primary_category}
    if not chosen:
        chosen = implied
    return [s for s in SUBTHEME_NAMES if s in chosen]


def derive_type(tags) -> str:
    tags = set(tags or [])
    return next((kind for tag, kind in _TYPE_FROM_TAG if tag in tags), 'research')


def picker_groups() -> list[dict]:
    """Shape the editor's tag picker consumes."""
    return [
        {
            "category": label,
            "tags": list(tags) if label in DISPLAY_ONLY_GROUPS else [label, *tags],
        }
        for label, tags in TAG_GROUPS
    ]

