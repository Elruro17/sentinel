"""Physical half-space Green functions and covariance-weighted fixed-rake slip inversion.

Uniform isotropic flat free-surface approximation, Nikkhoo & Walter (2015).
Geometry/rakes are inputs, not inferred or certified by the numerical solution.
"""
from datetime import datetime, timedelta
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from cutde import halfspace, geometry

class Origin(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    latitude:float=Field(ge=-90,le=90)
    longitude:float=Field(ge=-180,le=180)

class FaultPatch(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    id:str=Field(min_length=1,max_length=100)
    corners_lon_lat_depth_km:list[tuple[float,float,float]]=Field(min_length=4,max_length=4)
    rake_deg:float=Field(ge=-360,le=360)
    slip_m:float=Field(default=0,ge=0,le=100)
    @model_validator(mode='after')
    def corners(self):
        if any(abs(lon)>180 or abs(lat)>90 or not 0<depth<=700 for lon,lat,depth in self.corners_lon_lat_depth_km):raise ValueError('Invalid subsurface fault corners')
        return self

def local_m(lon,lat,origin):
    p,c,d=np.radians([lat,origin.latitude,lon-origin.longitude])
    angle=np.arccos(np.clip(np.sin(c)*np.sin(p)+np.cos(c)*np.cos(p)*np.cos(d),-1,1))
    f=1 if abs(angle)<1e-10 else angle/np.sin(angle)
    return np.array([6371008.8*f*np.cos(p)*np.sin(d),6371008.8*f*(np.cos(c)*np.sin(p)-np.sin(c)*np.cos(p)*np.cos(d)),0.])

def green_matrix(origin,patches,stations,poisson_ratio):
    if not 0<poisson_ratio<.5:raise ValueError('Poisson ratio must be between 0 and 0.5')
    if len({p.id for p in patches})!=len(patches):raise ValueError('Duplicate fault patches')
    triangles=[];directions=[]
    for patch in patches:
        corners=np.array([local_m(lon,lat,origin)+[0,0,-depth*1000] for lon,lat,depth in patch.corners_lon_lat_depth_km])
        for indices in [(0,1,2),(0,2,3)]:
            tri=corners[list(indices)].copy();normal=np.cross(tri[1]-tri[0],tri[2]-tri[0])
            if np.linalg.norm(normal)<1:raise ValueError('Degenerate fault triangle')
            if normal[2]<0:tri=tri[[0,2,1]]
            triangles.append(tri)
            directions.append([np.cos(np.radians(patch.rake_deg)),np.sin(np.radians(patch.rake_deg)),0.])
    tris=np.asarray(triangles,dtype=np.float64)
    points=np.asarray([local_m(s['longitude'],s['latitude'],origin) for s in stations],dtype=np.float64)
    if any(np.linalg.norm(p[:2])>500_000 for p in points) or np.max(np.linalg.norm(tris[:,:,:2],axis=2))>500_000:raise ValueError('Flat regional operator limited to 500 km from origin')
    # Each rectangular patch is two triangles carrying the same unit slip/rake.
    tensor=halfspace.disp_matrix(points,tris,poisson_ratio)
    triangle_g=np.einsum('ocpj,pj->ocp',tensor,np.asarray(directions))
    g=triangle_g.reshape(len(stations),3,len(patches),2).sum(axis=3)*1000
    if not np.isfinite(g).all():raise ValueError('Singular/nonfinite elastic response')
    def basis(lat,lon):
        p,l=np.radians([lat,lon])
        return np.array([[-np.sin(l),np.cos(l),0],[-np.sin(p)*np.cos(l),-np.sin(p)*np.sin(l),np.cos(p)],[np.cos(p)*np.cos(l),np.cos(p)*np.sin(l),np.sin(p)]])
    origin_basis=basis(origin.latitude,origin.longitude)
    # Observations and their covariance are station-local ENU, not the origin's ENU.
    for i,s in enumerate(stations):g[i]=(basis(s['latitude'],s['longitude'])@origin_basis.T)@g[i]
    return g.reshape(len(stations)*3,len(patches))

def published_prediction(snapshot,gnss,poisson_ratio=.25):
    model=snapshot.get('fault_model')
    if not model:return {'status':'published_fault_model_missing'}
    origin=Origin(latitude=snapshot['event']['coordinates'][1],longitude=snapshot['event']['coordinates'][0])
    patches=[FaultPatch.model_validate({k:p[k] for k in ['id','corners_lon_lat_depth_km','rake_deg','slip_m']}) for p in model['patches']]
    stations=gnss.get('stations',[])
    if not stations:return {'status':'GNSS_station_positions_missing'}
    g=green_matrix(origin,patches,stations,poisson_ratio);prediction=(g@np.array([p.slip_m for p in patches])).reshape(-1,3)
    return {'status':'published_slip_forward_scenario','event_id':snapshot['event_id'],'origin':origin.model_dump(),'poisson_ratio':poisson_ratio,
            'method':'cutde_26.3.6_Nikkhoo_Walter_2015_elastic_halfspace','units':'mm','basis':'station_local_east_north_up',
            'station_predictions':[{'id':s['id'],'latitude':s['latitude'],'longitude':s['longitude'],'predicted_enu_mm':v.tolist(),
                                    'series_end':s['end'],'post_event_series_available':s['end']>snapshot['event']['timestamp']} for s,v in zip(stations,prediction)],
            'fault_sha256':model['sha256'],'observed_displacement_fit':False,'forecast_available':False,
            'gnss_sources':{s['id']:s['sha256'] for s in stations},
            'assumptions':['homogeneous_isotropic_flat_halfspace','zero_elevation_observation_surface','regional_projection_approximation','published_slip_and_rake_not_reestimated']}

def estimate_gnss_steps(gnss,event_time,days=7):
    """GLS pre/post position differences. No interpolation over absent post-event epochs."""
    event=datetime.fromisoformat(event_time);stations=[];excluded=[]
    for station in gnss.get('stations',[]):
        pre=[r for r in station['samples'] if event-timedelta(days=days)<=datetime.fromisoformat(r['timestamp'])<event]
        post=[r for r in station['samples'] if event<=datetime.fromisoformat(r['timestamp'])<event+timedelta(days=days)]
        if len(pre)<3 or len(post)<3:
            excluded.append({'id':station['id'],'reason':'insufficient_pre_post_epochs','pre':len(pre),'post':len(post)});continue
        def mean(rows):
            precisions=[np.linalg.inv(np.array(r['covariance_enu_mm2'])) for r in rows]
            covariance=np.linalg.inv(sum(precisions))
            return covariance@sum(p@np.array(r['graticule_enu_mm']) for p,r in zip(precisions,rows)),covariance
        before,cb=mean(pre);after,ca=mean(post)
        stations.append({'id':station['id'],'latitude':station['latitude'],'longitude':station['longitude'],
                         'displacement_enu_mm':(after-before).tolist(),'covariance_enu_mm2':(ca+cb).tolist(),'source_sha256':station['sha256'],
                         'reference_frame':station['reference_frame'],'pre_epochs':len(pre),'post_epochs':len(post)})
    return {'stations':stations,'excluded':excluded,'epoch':event_time,'window_days':days,
            'uncertainty':'formal_measurement_only_independent_epochs_no_trend_seasonality_equipment_or_common_mode_correction'}

def invert_physical(origin,patches,stations,poisson_ratio,regularization):
    """GLS uses all within-epoch ENU covariance; no made-up diagonal observation errors."""
    if not stations:raise ValueError('No observed pre/post GNSS displacements')
    g=green_matrix(origin,patches,stations,poisson_ratio);d=[];a=[]
    for i,s in enumerate(stations):
        c=np.asarray(s['covariance_enu_mm2'],dtype=float)
        if c.shape!=(3,3) or not np.isfinite(c).all() or not np.allclose(c,c.T):raise ValueError('Invalid observation covariance')
        try:l=np.linalg.cholesky(c)
        except np.linalg.LinAlgError:raise ValueError('Positive definite observation covariance required') from None
        a.append(np.linalg.solve(l,g[3*i:3*i+3]));d.extend(np.linalg.solve(l,np.asarray(s['displacement_enu_mm'])))
    a=np.vstack(a);d=np.array(d);rank=int(np.linalg.matrix_rank(a));p=len(patches)
    if rank<p:raise ValueError(f'Only {rank} independent constraints for {p} patches; reduce model complexity or add observations')
    if regularization<0 or not np.isfinite(regularization):raise ValueError('Invalid regularization')
    normal=a.T@a+regularization*np.eye(p)
    if np.linalg.cond(normal)>1e12:raise ValueError('Physical inversion is ill-conditioned')
    inverse=np.linalg.inv(normal);slip=inverse@a.T@d;prediction=g@slip
    covariance=inverse@(a.T@a)@inverse
    return {'status':'experimental_generated_elastic_operator','rank':rank,'patches':[{'id':q.id,'slip_m':float(slip[i]),'measurement_standard_error_m':float(np.sqrt(covariance[i,i]))} for i,q in enumerate(patches)],
            'predicted_enu_mm':prediction.reshape(-1,3).tolist(),'weighted_residual_norm':float(np.linalg.norm(a@slip-d)),
            'resolution_matrix':(inverse@(a.T@a)).tolist(),'green_mm_per_meter':g.tolist(),
            'assumptions':['fixed_geometry_and_rake','flat_homogeneous_elastic_halfspace','formal_measurement_covariance_only','signed_slip_coefficients'],
            'asperities_inferred':False,'forecast_available':False}
