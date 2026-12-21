import numpy as np
from engine.volumetric import fit_plane, local_coordinates, model_volume


def test_plane_orientation_dimensions_and_outliers():
    points = np.array([[x,y,10+x] for x in range(5) for y in range(5)], dtype=float)
    points = np.vstack([points, [2,2,50]])
    ids = list(map(str,range(len(points))))
    result = fit_plane(points, ids)
    assert result['status'] == 'candidate'
    assert result['inlier_count'] == 25
    assert abs(result['dip_deg']-45) < 1e-6
    assert abs(result['strike_deg']) < 1e-6
    assert result['rms_km'] < 1e-6
    assert fit_plane(points, ids) == result
    assert min(result['extent_km']) >= 4


def test_reject_line_and_insufficient_points():
    assert fit_plane(np.zeros((5,3)),list('abcde'))['status'] == 'insufficient_points'
    line=np.array([[i,i,i] for i in range(12)])
    assert fit_plane(line,list(map(str,range(12))))['status'] != 'candidate'
    cloud=np.random.default_rng(1).uniform(-10,10,(100,3))
    assert fit_plane(cloud,list(map(str,range(100))))['status'] != 'candidate'


def test_coordinate_units_dateline_and_sparse_voxel_conservation():
    events=[{'id':'a','latitude':0,'longitude':179.99,'depth':5,'magnitude':3},
            {'id':'b','latitude':0,'longitude':-179.99,'depth':40,'magnitude':4}]
    origin, points=local_coordinates(events)
    assert abs(origin['longitude']) > 179
    assert 2.2 < abs(points[0,0]-points[1,0]) < 2.3
    assert points[:,2].tolist() == [5,40]
    volume=model_volume(events,[])
    assert sum(v['count'] for v in volume['voxels']) == 2
    assert volume['moment_weighting_available'] is False
    assert model_volume([],[])['voxels'] == []
    # Coincident observations share one 1 km cube, retaining IDs.
    events[1].update(latitude=0,longitude=179.99,depth=5)
    volume=model_volume(events,[])
    assert len(volume['voxels']) == 1 and volume['voxels'][0]['count'] == 2


def test_equal_depth_plane_is_explicitly_flagged():
    points = np.array([[x,y,5] for x in range(4) for y in range(4)])
    result = fit_plane(points, list(map(str,range(len(points)))))
    assert result['status'] == 'candidate'
    assert result['constant_depth'] is True
    assert result['strike_deg'] is None and result['dip_deg'] == 0


def test_layer_mesh_preserves_depth_and_does_not_bridge_large_gaps():
    from engine.volumetric import triangulate_layer
    points = np.array([[0,0,8],[5,0,9],[0,5,10]],dtype=float)
    mesh = triangulate_layer(points,list('abc'),horizontal_km=8,vertical_km=3)
    assert mesh['status'] == 'modeled' and len(mesh['triangles']) == 1
    assert sorted(p[2] for p in mesh['vertices']) == [8,9,10]
    assert triangulate_layer(points,list('abc'),horizontal_km=4)['status'] == 'unsupported_edges'
    assert triangulate_layer(points,list('abc'),vertical_km=1)['status'] == 'insufficient_support'
    assert triangulate_layer(points[:2],list('ab'))['status'] == 'insufficient_support'


def test_layer_mesh_rejects_lines_and_conflicting_coincident_depths():
    from engine.volumetric import triangulate_layer
    line=np.array([[0,0,5],[1,1,5],[2,2,5]],dtype=float)
    assert triangulate_layer(line,list('abc'))['status'] == 'degenerate_geometry'
    duplicate=np.array([[0,0,5],[0,0,40],[2,0,6],[0,2,7]],dtype=float)
    mesh=triangulate_layer(duplicate,list('abcd'))
    assert mesh['ambiguous_observations'] == 0
    assert mesh['status'] == 'modeled'
    assert len(mesh['triangles']) == 1
    assert mesh['unsupported_event_count'] == 1


def test_stacked_sheets_preserve_support_without_cross_depth_bridges():
    from engine.volumetric import triangulate_layer
    points = np.array([[x,y,z] for z in [5,20] for x,y in [(0,0),(2,0),(0,2),(2,2)]],dtype=float)
    mesh = triangulate_layer(points, list(map(str,range(8))), horizontal_km=4, vertical_km=3)
    assert len(mesh['triangles']) == 4
    assert mesh['supported_event_count'] == 8
    assert len(mesh['sheets']) == 2
    for face in mesh['triangles']:
        assert np.ptp(np.array(mesh['vertices'])[face,2]) == 0
    assert mesh == triangulate_layer(points[::-1],list(map(str,range(8)))[::-1],4,3)
