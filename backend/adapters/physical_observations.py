"""Bounded public physical-data ingestion. No inferred observations or silent frame fusion."""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
import json
import math
import re
import xml.etree.ElementTree as ET
import httpx
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator
from adapters.geodesy_adapter import fetch_provider, ProviderRequest

NGL = 'https://geodesy.unr.edu'
USGS = 'https://earthquake.usgs.gov'
ASF = 'https://api.daac.asf.alaska.edu/services/search/param'

def download(url, params=None, limit=8_000_000):
    if urlparse(url).scheme != 'https' or urlparse(url).netloc not in ('geodesy.unr.edu', 'earthquake.usgs.gov', 'api.daac.asf.alaska.edu'):
        raise ValueError('Unregistered physical-data origin')
    with httpx.Client(timeout=40, follow_redirects=False) as client, client.stream('GET',url,params=params) as response:
        response.raise_for_status(); chunks=[]; size=0
        for chunk in response.iter_bytes():
            size+=len(chunk)
            if size>limit: raise ValueError('Physical source exceeds bounded download size')
            chunks.append(chunk)
        return b''.join(chunks)

def provenance(url, raw):
    return {'source':url,'sha256':sha256(raw).hexdigest(),'retrieved_at':datetime.now(timezone.utc).isoformat()}

class PhysicalScope(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    latitude:float=Field(default=7.65,ge=-90,le=90)
    longitude:float=Field(default=-80.55,ge=-180,le=180)
    radius_km:float=Field(default=250,ge=1,le=500)
    history_days:int=Field(default=365,ge=30,le=3650)
    station_limit:int=Field(default=8,ge=1,le=12)

def distance(lat,lon,lat2,lon2):
    a,b=np.radians([lat,lat2]);d=np.radians(lon2-lon)
    return float(6371.0088*np.arccos(np.clip(np.sin(a)*np.sin(b)+np.cos(a)*np.cos(b)*np.cos(d),-1,1)))

def parse_tenv3(text, station, start, now):
    """NGL documented 23-column solution; preserve full ENU measurement covariance."""
    rows=[]; meridian=None
    for line in text.splitlines():
        c=line.split()
        if not c or c[0]=='site':continue
        if len(c)!=23 or c[0]!=station:raise ValueError('Unexpected tenv3 station/columns')
        values=np.array([float(x) for x in c[2:]],dtype=float)
        if not np.isfinite(values).all():raise ValueError('Nonfinite GNSS solution')
        epoch=datetime(1858,11,17,tzinfo=timezone.utc)+timedelta(days=float(c[3]))
        if epoch<start or epoch>now:continue
        # A changed longitude zone changes the graticule origin; do not join it silently.
        if meridian is not None and float(c[6])!=meridian:raise ValueError('GNSS reference meridian changed; split series required')
        meridian=float(c[6]);sigma=np.array([float(x)*1000 for x in c[14:17]])
        correlations=np.array([float(x) for x in c[17:20]])
        if min(sigma)<=0 or max(abs(correlations))>1:raise ValueError('Invalid GNSS errors')
        covariance=np.diag(sigma*sigma)
        for (i,j),r in zip([(0,1),(0,2),(1,2)],correlations):covariance[i,j]=covariance[j,i]=r*sigma[i]*sigma[j]
        if np.linalg.eigvalsh(covariance).min()<=0:raise ValueError('Invalid GNSS covariance')
        position=[(float(c[i])+float(c[i+1]))*1000 for i in [7,9,11]]
        rows.append({'timestamp':epoch.isoformat(),'graticule_enu_mm':position,'sigma_enu_mm':sigma.tolist(),'covariance_enu_mm2':covariance.tolist(),
                     'latitude':float(c[20]),'longitude':(float(c[21])+180)%360-180,'height_m':float(c[22])})
    rows.sort(key=lambda r:r['timestamp'])
    if len(rows)<3 or len({r['timestamp'] for r in rows})!=len(rows):raise ValueError('Insufficient or duplicate GNSS epochs')
    baseline=np.array(rows[0]['graticule_enu_mm'])
    for row in rows:row['relative_enu_mm']=(np.array(row['graticule_enu_mm'])-baseline).tolist()
    gaps=[(datetime.fromisoformat(b['timestamp'])-datetime.fromisoformat(a['timestamp'])).days for a,b in zip(rows,rows[1:])]
    return {'id':station,'latitude':rows[-1]['latitude'],'longitude':rows[-1]['longitude'],'height_m':rows[-1]['height_m'],
            'start':rows[0]['timestamp'],'end':rows[-1]['timestamp'],'sample_count':len(rows),'age_days':(now-datetime.fromisoformat(rows[-1]['timestamp'])).days,
            'max_gap_days':max(gaps),'reference_meridian_deg':meridian,'reference_frame':'IGS20','basis':'east_north_up',
            'units':'mm','baseline_epoch':rows[0]['timestamp'],'samples':rows,'coseismic_displacement_available':False,
            'interpretation':'processed_position_series_includes_trend_seasonal_noise_and_possible_equipment_steps'}

def fetch_gnss(scope):
    inventory=fetch_provider(ProviderRequest(provider='unr_midas'))
    stations=sorted([s for s in inventory['stations'] if distance(scope.latitude,scope.longitude,s['latitude'],s['longitude'])<=scope.radius_km],
                    key=lambda s:distance(scope.latitude,scope.longitude,s['latitude'],s['longitude']))[:scope.station_limit]
    now=datetime.now(timezone.utc);start=now-timedelta(days=scope.history_days)
    def read(station):
        identity=station['id']
        if not re.fullmatch(r'[A-Z0-9_]{4}',identity):raise ValueError('Invalid station ID')
        url=f'{NGL}/gps_timeseries/IGS20/tenv3/IGS20/{identity}.tenv3'
        try:
            raw=download(url);result=parse_tenv3(raw.decode(),identity,start,now)
            return dict(result,**provenance(url,raw),velocity_enu_mm_year=station['velocity_enu_mm_year'],velocity_sigma_enu_mm_year=station['uncertainty_enu_mm_year'],station_page=f'{NGL}/NGLStationPages/stations/{identity}.sta')
        except Exception:return {'id':identity,'status':'unavailable_or_invalid','source':url}
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(read,stations))
    good=[r for r in results if 'samples' in r]
    if not good:raise ValueError('No usable regional GNSS series')
    return {'provider':'ngl_tenv3','reference_frame':'IGS20','retrieved_at':now.isoformat(),'scope':scope.model_dump(),'stations':good,
            'failures':[r for r in results if 'samples' not in r],'velocity_inventory':inventory,
            'citation':'https://doi.org/10.1029/2018EO104623','equipment_step_correction_applied':False}

class RadarScope(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    latitude:float=Field(default=7.65,ge=-90,le=90)
    longitude:float=Field(default=-80.55,ge=-180,le=180)
    start:AwareDatetime
    end:AwareDatetime
    @model_validator(mode='after')
    def window(self):
        if self.end<=self.start or (self.end-self.start).days>365 or self.end>datetime.now(timezone.utc):raise ValueError('Use a historical radar window up to 365 days')
        return self

def fetch_radar(scope):
    params={'platform':'Sentinel-1','processingLevel':'SLC','intersectsWith':f'POINT({scope.longitude} {scope.latitude})',
            'start':scope.start.isoformat(),'end':scope.end.isoformat(),'maxResults':100,'output':'geojson'}
    raw=download(ASF,params);data=json.loads(raw);features=data['features']
    if not isinstance(features,list) or len(features)>100:raise ValueError('Invalid ASF response')
    return dict(provenance(ASF,raw),provider='asf_sentinel1',query=params,features=features,count=len(features),truncated=len(features)==100,
                displacement_available=False,status='sar_acquisition_metadata_not_insar_displacement',
                next_step='compatible_pre_post_pair_earthdata_download_and_interferometric_processing',reference='https://hyp3-docs.asf.alaska.edu/guides/insar_product_guide/')

def preferred_product(products,kind):
    valid=[p for p in products.get(kind,[]) if p.get('status')!='DELETE']
    return max(valid,key=lambda p:(p.get('preferredWeight',0),p.get('updateTime',0)),default=None)

def parse_fault_geojson(data):
    patches=[]
    for i,f in enumerate(data.get('features',[])):
        if f['geometry']['type']!='Polygon':raise ValueError('Unexpected fault geometry')
        ring=f['geometry']['coordinates'][0];p=f['properties']
        if len(ring)!=5 or ring[0]!=ring[-1]:raise ValueError('Expected four finite-fault corners')
        corners=[[float(v[0]),float(v[1]),float(v[2])/1000] for v in ring[:4]]
        values=[x for v in corners for x in v]+[float(p['slip']),float(p['rake'])]
        if not np.isfinite(values).all() or min(v[2] for v in corners)<=0 or float(p['slip'])<0 or any(abs(v[0])>180 or abs(v[1])>90 for v in corners):raise ValueError('Invalid finite-fault values')
        patches.append({'id':f'ffm:{i}','corners_lon_lat_depth_km':corners,'slip_m':float(p['slip']),'rake_deg':float(p['rake']),
                        'moment_nm':p.get('sf_moment'),'rupture_time_s':p.get('trup')})
    if not 1<=len(patches)<=1000:raise ValueError('Invalid finite-fault patch count')
    return patches

def parse_phases(raw):
    root=ET.fromstring(raw);ns={'b':'http://quakeml.org/xmlns/bed/1.2'};picks=[]
    for p in root.findall('.//b:pick',ns):
        waveform=p.find('b:waveformID',ns)
        picks.append({'id':p.attrib.get('publicID'),'timestamp':p.findtext('b:time/b:value',namespaces=ns),
                      'uncertainty_s':p.findtext('b:time/b:uncertainty',namespaces=ns),'phase':p.findtext('b:phaseHint',namespaces=ns),
                      'waveform_id':dict(waveform.attrib) if waveform is not None else {}})
    return {'picks':picks,'pick_count':len(picks),'arrival_count':len(root.findall('.//b:arrival',ns)),
            'waveforms_downloaded':False,'travel_time_inversion_available':False}

def parse_fsp_context(text):
    """Expose published input counts and velocity structure without treating them as new observations."""
    names=re.search(r'% Data\s*:(.*)',text)
    counts=re.search(r'% NoS\s*:(.*)',text)
    usage=dict(zip(names.group(1).split(),map(int,counts.group(1).split()))) if names and counts else {}
    layers=[]
    section=text.split('% [km] [km/s] [km/s] [g/cm^3]',1)
    if len(section)==2:
        for line in section[1].splitlines():
            fields=line.lstrip('% ').split()
            if not fields:continue
            try:values=list(map(float,fields))
            except ValueError:break
            if len(values)!=6 or not np.isfinite(values).all():break
            layers.append(dict(zip(['depth_km','vp_km_s','vs_km_s','density_g_cm3','qp','qs'],values)))
    return {'published_input_counts':usage,'velocity_layers':layers,'independent_Sentinel_inversion':False}

def fetch_usgs_event(event_id):
    if not re.fullmatch(r'[a-z]{2}[a-zA-Z0-9]{3,25}',event_id):raise ValueError('Invalid ComCat event ID')
    url=f'{USGS}/fdsnws/event/1/query';raw=download(url,{'eventid':event_id,'format':'geojson'});d=json.loads(raw)
    products=d['properties'].get('products',{});result=dict(provenance(url,raw),provider='usgs_comcat',event_id=d['id'],
        event={'magnitude':d['properties']['mag'],'magnitude_type':d['properties'].get('magType'),'timestamp':datetime.fromtimestamp(d['properties']['time']/1000,timezone.utc).isoformat(),
               'place':d['properties'].get('place'),'coordinates':d['geometry']['coordinates']},event_url=f'{USGS}/earthquakes/eventpage/{d["id"]}',
        product_kinds=sorted(products),fault_model=None,phases=None)
    for kind in ['origin','moment-tensor','focal-mechanism','finite-fault','phase-data']:
        p=preferred_product(products,kind)
        if not p:continue
        # Retain scientific fields only; do not propagate author email addresses into the UI/LLM.
        props={k:v for k,v in p.get('properties',{}).items() if k not in ['senderemail','sendername']}
        result[kind.replace('-','_')]={'source':p['source'],'code':p['code'],'updated_at':datetime.fromtimestamp(p['updateTime']/1000,timezone.utc).isoformat(),'properties':props}
        contents=p.get('contents',{})
        if kind=='finite-fault' and 'FFM.geojson' in contents:
            u=contents['FFM.geojson']['url'];blob=download(u,limit=2_000_000)
            result['fault_model']=dict(provenance(u,blob),patches=parse_fault_geojson(json.loads(blob)),interpretation='published_USGS_rupture_inversion_not_Sentinel_reconstruction',event_id=d['id'],properties=props)
            # FSP retains velocity structure and data counts, useful for later physical comparisons.
            if 'complete_inversion.fsp' in contents:
                u=contents['complete_inversion.fsp']['url'];blob=download(u,limit=2_000_000)
                result['fault_model']['fsp']=dict(provenance(u,blob),text=blob.decode())
                result['fault_model']['physical_context']=parse_fsp_context(blob.decode())
        if kind=='phase-data' and 'quakeml.xml' in contents:
            u=contents['quakeml.xml']['url'];blob=download(u,limit=4_000_000)
            result['phases']=dict(provenance(u,blob),**parse_phases(blob))
    result['location_uncertainty']= {k:result.get('origin',{}).get('properties',{}).get(v) for k,v in [('horizontal_km','horizontal-error'),('depth_km','vertical-error'),('magnitude','magnitude-error')]}
    return result
