"""Read-only local analytical agent: evidence inspection, no model mutation.

An explicit deterministic workflow, not a language model or earthquake predictor.
Reports retain input identities and configuration for reproducibility.
"""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json


def inspect_evidence(observations, tectonics, filters):
    events = observations['events']
    volume = observations['volume']
    findings = []
    def finding(code, es, en, evidence):
        findings.append({'code': code, 'es': es, 'en': en, 'evidence': evidence})
    count = len(events)
    depths = Counter(e['depth'] for e in events)
    repeated = [{'depth_km': depth, 'count': n} for depth,n in sorted(depths.items()) if n >= max(3, count*.1)]
    if repeated:
        finding('repeated_depths', 'Las profundidades repetidas pueden reflejar redondeo o valores fijados. Revisar la calidad del catálogo antes de interpretar planos horizontales.',
                'Repeated depths may reflect rounding or fixed solutions. Review catalog quality before interpreting horizontal planes.', repeated)
    for mesh in volume['layer_meshes']:
        finding('mesh_support', 'Cobertura geométrica del grupo; los puntos sin soporte permanecen visibles sin superficie forzada.',
                'Group geometric coverage; unsupported points remain visible without a forced surface.',
                {key:mesh.get(key) for key in ['group_id','number','status','supported_event_count','unsupported_event_count','horizontal_limit_km','vertical_limit_km','sheets']})
    if not events:
        finding('empty_selection', 'No hay observaciones en estos filtros.', 'No observations match these filters.', filters)
    coverage = volume.get('moment_coverage', {})
    if coverage.get('unknown_or_non_mw',0):
        finding('moment_missing', 'Solo las magnitudes Mw identificadas permiten calcular momento sísmico; el resto conserva conteos.',
                'Only identified Mw magnitudes support seismic moment; remaining observations retain counts.', coverage)
    quality={key:sum(e.get(key) is not None for e in events) for key in ['horizontal_error_km','depth_error_km','magnitude_error']}
    finding('location_uncertainty_coverage' if any(quality.values()) else 'location_uncertainty_missing',
            'Cobertura de errores publicados por la fuente; los valores ausentes permanecen desconocidos. Las tolerancias geométricas no son precisión de los hipocentros.',
            'Published uncertainty coverage; absent errors remain unknown. Geometry tolerances are not hypocenter accuracy.',dict(quality,total_events=count))
    research=observations.get('research')
    if research:
        finding('civil_research_context','Exposición y resultados experimentales disponibles; población no significa daño ni los resultados aislados validan un pronóstico.',
                'Exposure and experimental outcomes are available; population is not damage and isolated evaluations do not validate forecasts.',research)
        physical=research.get('physical_observations')
        if physical:
            epoch=physical.get('usgs',{}).get('event',{}).get('timestamp')
            stations=physical.get('stations',[])
            spanning=[s['id'] for s in stations if epoch and s['start']<=epoch<s['end']]
            finding('physical_observation_coverage',
                    'Series GNSS, ruptura publicada y fases disponibles con procedencia. La cobertura antes/después debe verificarse para ajustar deslizamiento; escenas SAR no equivalen a desplazamiento InSAR y el modelo publicado no es una medición de Sentinel.',
                    'GNSS series, published rupture and phase picks retain provenance. Pre/post coverage is required to fit slip; SAR scenes are not InSAR displacement and the published model is not a Sentinel measurement.',
                    {'gnss_stations':len(stations),'series_spanning_usgs_epoch':spanning,'event_id':physical.get('usgs',{}).get('event_id'),
                     'published_fault_patches':physical.get('fault_patch_count',0),'phase_picks':physical.get('phases',{}).get('pick_count',0),
                     'waveforms_downloaded':physical.get('phases',{}).get('waveforms_downloaded',False),
                     'insar_displacement_available':physical.get('radar',{}).get('displacement_available',False),
                     'surface_scenario_is_observed_fit':physical.get('prediction',{}).get('observed_displacement_fit',False)})

    finding('physical_inputs_pending', 'Para inferir estructura tectónica se necesitan mecanismos focales, geometría regional y deformación compatible; el número de triángulos no mide certeza.',
            'Inferring tectonic structure requires focal mechanisms, regional geometry and compatible deformation; triangle count does not measure certainty.',
            {'asperities':tectonics['asperities']['status'], 'omori_status':tectonics['omori'].get('status'), 'coulomb_status':tectonics['coulomb'].get('status')})
    provenance = {'source': observations['source'], 'filters':filters,
                  'events':[{key:e.get(key) for key in ['id','timestamp','latitude','longitude','depth','magnitude','magnitude_type','horizontal_error_km','depth_error_km','magnitude_error']} for e in sorted(events,key=lambda e:e['id'])],
                  'clustering_parameters':observations['clustering']['parameters'], 'profile':tectonics['profile'],
                  'research':observations.get('research'), 'mesh_method':'depth_partitioned_delaunay', 'tectonic_scenarios':tectonics}
    digest = sha256(json.dumps(provenance,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return {'status':'active', 'agent_type':'deterministic_evidence_workflow', 'version':'1.0',
            'generated_at':datetime.now(timezone.utc).isoformat(), 'input_digest':digest,
            'observation_count':count, 'triangle_count':sum(len(m['triangles']) for m in volume['layer_meshes']),
            'findings':findings,'provenance':provenance,'forecast_available':False,
            'model_mutation_allowed':False, 'llm_connected':False,
            'communication_policy':'observations_and_conditional_scenarios_no_alarm'}
