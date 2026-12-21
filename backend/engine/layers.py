def depth_layer(depth):
    if depth <= 15:
        return "shallow"
    if depth <= 30:
        return "intermediate"
    return "deep"
