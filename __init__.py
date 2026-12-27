def classFactory(iface):
    from .plugin import CrossLayerAvoidOverlap
    return CrossLayerAvoidOverlap(iface)
