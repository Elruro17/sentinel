"""Conservation-preserving population aggregation and public facility adapters."""
from collections import defaultdict
from datetime import datetime,timezone
from hashlib import sha256
import math
import tempfile
import h3
import httpx
import numpy as np

SOURCES={
 'worldpop_pan_2020':{'name':'WorldPop Panama 2020 UN-adjusted constrained','year':2020,'units':'people_per_pixel','crs':'EPSG:4326','native_resolution':'3 arc seconds (~100 m)',
 'url':'https://data.worldpop.org/GIS/Population/Global_2000_2020_Constrained/2020/BSGM/PAN/pan_ppp_2020_UNadj_constrained.tif',
 'reference':'https://hub.worldpop.org/geodata/summary?id=50044','license':'CC BY 4.0','nodata_semantics':'WorldPop mapped unsettled cells: excluded, never substituted with zero'},
 'custom_h3':{'name':'Researcher H3 population dataset','year':None,'units':'people_per_cell','reference':None,'requires_admin_import':True}}

def aggregate_raster(path,resolution=6):
 import rasterio
 from rasterio.windows import Window
 with rasterio.open(path) as dataset:
  if dataset.count!=1 or dataset.crs!=rasterio.crs.CRS.from_epsg(4326):raise ValueError('Population raster must be single-band EPSG:4326')
  if dataset.width*dataset.height>40_000_000:raise ValueError('Raster exceeds regional processing limit')
  if dataset.transform.b or dataset.transform.d:raise ValueError('Rotated rasters require prior reprojection')
  cells=defaultdict(lambda:{'population':0.0,'valid_pixels':0,'nodata_pixels':0})
  total=0.0
  for row in range(0,dataset.height,64):
   values=dataset.read(1,window=Window(0,row,dataset.width,min(64,dataset.height-row)),masked=True)
   mask=np.ma.getmaskarray(values)|~np.isfinite(values.data)
   if np.any(values.data[~mask]<0):raise ValueError('Population counts cannot be negative')
   # Every raster pixel is assigned once by its center; missing coverage is retained.
   for j in range(values.shape[0]):
    lat=dataset.transform.f+dataset.transform.e*(row+j+.5)
    for col in range(dataset.width):
     lon=dataset.transform.c+dataset.transform.a*(col+.5)
     if not -90<=lat<=90 or not -180<=lon<=180:raise ValueError('Invalid raster coordinates')
     cell=cells[h3.latlng_to_cell(lat,lon,resolution)]
     if mask[j,col]:cell['nodata_pixels']+=1
     else:
      value=float(values.data[j,col]);cell['population']+=value;cell['valid_pixels']+=1;total+=value
  result=[{'cell':key,**value,'population':value['population'] if value['valid_pixels'] else None} for key,value in sorted(cells.items())]
  if not math.isclose(math.fsum(c['population'] or 0 for c in result),total,rel_tol=1e-10,abs_tol=1e-6):raise ValueError('Population conservation failed')
  return {'cells':result,'total_known_population':total,'h3_resolution':resolution,'aggregation':'pixel_center_assignment_conserves_counts',
          'raster_bounds':list(dataset.bounds),'native_resolution_degrees':[abs(dataset.transform.a),abs(dataset.transform.e)]}

def fetch_population(source):
 if source not in SOURCES or source=='custom_h3':raise ValueError('Choose a registered downloadable dataset')
 metadata=SOURCES[source]
 digest=sha256()
 with tempfile.NamedTemporaryFile(suffix='.tif') as file:
  with httpx.Client(timeout=60,follow_redirects=False) as client:
   with client.stream('GET',metadata['url']) as response:
    response.raise_for_status();size=0
    for block in response.iter_bytes():
     size+=len(block)
     if size>40*1024*1024:raise ValueError('Population download exceeds limit')
     file.write(block);digest.update(block)
  file.flush();result=aggregate_raster(file.name)
 return dict(result,source=source,metadata=metadata,sha256=digest.hexdigest(),retrieved_at=datetime.now(timezone.utc).isoformat())

def fetch_overpass_facilities():
 query='[out:json][timeout:40];area["ISO3166-1"="PA"]["admin_level"="2"]->.pa;nwr(area.pa)["amenity"~"^(hospital|clinic|fire_station|police)$"];out center tags;'
 with httpx.Client(timeout=55,follow_redirects=False,headers={'User-Agent':'Sentinel/0.2 civil exposure research','Accept':'application/json'}) as client:
  response=client.get('https://overpass.private.coffee/api/interpreter',params={'data':query})
  response.raise_for_status();data=response.json()
 if data.get('remark'):raise ValueError('Incomplete infrastructure query')
 features=[]
 for item in data.get('elements',[]):
  center=item.get('center',item);tags=item.get('tags',{})
  if 'lat' not in center or 'lon' not in center:continue
  features.append({'type':'Feature','geometry':{'type':'Point','coordinates':[center['lon'],center['lat']]},
   'properties':{'id':f"osm:{item['type']}:{item['id']}",'name':tags.get('name','Unnamed facility'),'kind':tags.get('amenity'),
    'officially_verified':False,'source':'OpenStreetMap','url':f"https://www.openstreetmap.org/{item['type']}/{item['id']}"}})
 return {'type':'FeatureCollection','features':features,'source':'OpenStreetMap / Overpass','endpoint':'https://overpass.private.coffee/api/interpreter','license':'ODbL 1.0',
  'retrieved_at':datetime.now(timezone.utc).isoformat(),'snapshot_at':data.get('osm3s',{}).get('timestamp_osm_base'),
  'coverage':'volunteered_mapping_not_complete_official_inventory'}

def population_geojson(snapshot):
 features=[]
 for cell in snapshot.get('cells',[]):
  boundary=[[lon,lat] for lat,lon in h3.cell_to_boundary(cell['cell'])];boundary.append(boundary[0])
  population=cell['population'];area=h3.cell_area(cell['cell'],'km^2')
  features.append({'type':'Feature','geometry':{'type':'Polygon','coordinates':[boundary]},'properties':dict(cell,density=None if population is None else population/area,area_km2=area)})
 return {'type':'FeatureCollection','features':features}

def distance_km(lat1,lon1,lat2,lon2):
 a,b=math.radians(lat1),math.radians(lat2);v=math.sin((b-a)/2)**2+math.cos(a)*math.cos(b)*math.sin(math.radians(lon2-lon1)/2)**2
 return 6371.0088*2*math.asin(math.sqrt(min(1,max(0,v))))

def context_at(population,facilities,latitude,longitude,radius):
 selected=[c for c in population.get('cells',[]) if distance_km(latitude,longitude,*h3.cell_to_latlng(c['cell']))<=radius]
 nearby=[f for f in facilities.get('features',[]) if distance_km(latitude,longitude,f['geometry']['coordinates'][1],f['geometry']['coordinates'][0])<=radius]
 unknown=sum(c.get('nodata_pixels',0) for c in selected)
 return {'known_population':math.fsum(c['population'] or 0 for c in selected) if any(c['population'] is not None for c in selected) else None,
  'selected_cells':[c['cell'] for c in selected],'nodata_pixels':unknown,'unknown_cell_count':sum(c['population'] is None for c in selected),'facilities':nearby,'radius_km':radius,
  'selection':'whole_H3_cells_with_centers_inside_radius_not_exact_buffer_population',
  'population_metadata':population.get('metadata'),'population_sha256':population.get('sha256'),'coverage_complete':False,
  'interpretation':'geographic_context_not_damage_or_seismic_risk'}


def fetch_geofabrik_facilities():
 """Read only POI layers from the official bounded Panama OSM extract."""
 import io,zipfile,shapefile
 root='https://download.geofabrik.de/central-america/panama-latest-free.shp.zip'
 digest=sha256();modified=None
 with tempfile.NamedTemporaryFile(suffix='.zip') as file:
  with httpx.Client(timeout=90,follow_redirects=True,headers={'User-Agent':'Sentinel/0.2 civil exposure research'}) as client:
   with client.stream('GET',root) as response:
    response.raise_for_status();modified=response.headers.get('last-modified');size=0;resolved=str(response.url)
    for chunk in response.iter_bytes():
     size+=len(chunk)
     if size>120*1024*1024:raise ValueError('Regional infrastructure extract exceeds limit')
     file.write(chunk);digest.update(chunk)
  file.flush();features=[]
  with zipfile.ZipFile(file.name) as archive:
   names=archive.namelist()
   for stem in ['gis_osm_pois_free_1','gis_osm_pois_a_free_1']:
    parts={suffix:next((name for name in names if name.endswith(stem+'.'+suffix)),None) for suffix in ['shp','shx','dbf']}
    if not all(parts.values()):raise ValueError('Expected POI layers missing from infrastructure extract')
    if sum(archive.getinfo(name).file_size for name in parts.values())>100*1024*1024:raise ValueError('POI layer exceeds parsing limit')
    reader=shapefile.Reader(**{suffix:io.BytesIO(archive.read(name)) for suffix,name in parts.items()})
    for index,record in enumerate(reader.iterRecords()):
     data=record.as_dict();kind=data.get('fclass')
     if kind not in ('hospital','clinic','fire_station','police'):continue
     shape=reader.shape(index)
     if shape.shapeType==shapefile.POINT:lon,lat=shape.points[0]
     else:lo_x,lo_y,hi_x,hi_y=shape.bbox;lon,lat=(lo_x+hi_x)/2,(lo_y+hi_y)/2
     features.append({'type':'Feature','geometry':{'type':'Point','coordinates':[lon,lat]},
      'properties':{'id':f"geofabrik:{stem}:{data.get('osm_id',index)}",'name':data.get('name') or 'Unnamed facility','kind':kind,
       'source':'OpenStreetMap / Geofabrik','officially_verified':False,'position_method':'OSM_point_or_polygon_bbox_center'}})
    reader.close()
 return {'type':'FeatureCollection','features':features,'source':'OpenStreetMap / Geofabrik','license':'ODbL 1.0',
  'reference':'https://download.geofabrik.de/central-america/panama.html','download_url':resolved,'sha256':digest.hexdigest(),
  'snapshot_at':modified,'retrieved_at':datetime.now(timezone.utc).isoformat(),'coverage':'community_POI_extract_not_complete_official_inventory'}



def fetch_facilities(provider='geofabrik'):
 if provider=='overpass':return fetch_overpass_facilities()
 if provider=='geofabrik':return fetch_geofabrik_facilities()
 raise ValueError('Unsupported infrastructure provider')
