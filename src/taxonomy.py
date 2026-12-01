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


def picker_groups() -> list[dict]:
    """Shape the editor's tag picker consumes."""
    return [
        {
            "category": label,
            "tags": list(tags) if label in DISPLAY_ONLY_GROUPS else [label, *tags],
        }
        for label, tags in TAG_GROUPS
    ]

