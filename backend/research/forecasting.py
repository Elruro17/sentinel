"""Prospective, immutable count experiments with chronological evaluation."""
import math
from datetime import datetime,timedelta,timezone
from pydantic import BaseModel,ConfigDict,Field
from scipy.stats import poisson
from research.exposure import distance_km

class ForecastScope(BaseModel):
 model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
 latitude:float=Field(ge=-90,le=90)
 longitude:float=Field(ge=-180,le=180)
 radius_km:float=Field(default=100,gt=0,le=500)
 min_magnitude:float=Field(default=3,ge=-3,le=10)
 training_days:int=Field(default=14,ge=1,le=365)
 horizon_hours:float=Field(default=24,gt=0,le=720)

def matches(event,scope,start,end):
 stamp=datetime.fromisoformat(event['timestamp'])
 return start<=stamp<end and event['magnitude']>=scope['min_magnitude'] and distance_km(scope['latitude'],scope['longitude'],event['latitude'],event['longitude'])<=scope['radius_km']

def issue_forecast(catalog,scope,now):
 from hashlib import sha256
 import json
 params=scope.model_dump();start=now-timedelta(days=scope.training_days)
 # Never fit to events after issuance; preserve the complete training snapshot.
 training=sorted([e for e in catalog if matches(e,params,start,now)],key=lambda e:e['id'])
 if len(training)<20:raise ValueError('At least 20 training observations are required')
 rate=len(training)/scope.training_days;mean=rate*scope.horizon_hours/24
 return {'issued_at':now.isoformat(),'target_start':now.isoformat(),'target_end':(now+timedelta(hours=scope.horizon_hours)).isoformat(),
 'scope':params,'model':{'id':'homogeneous_poisson_baseline','version':'1.0','parameters':{'rate_per_day':rate,'training_count':len(training)}},
 'expected_count':mean,'probability_at_least_one':-math.expm1(-mean),'count_interval_95':[int(poisson.ppf(.025,mean)),int(poisson.ppf(.975,mean))],
 'training_snapshot':training,'input_digest':sha256(json.dumps(training,sort_keys=True).encode()).hexdigest(),
 'status':'experimental_unvalidated','catalog_completeness':'not_established','training_coverage':'feed_retention_and_observation_completeness_not_verified','forecast_available':False,
 'interpretation':'prospective_count_baseline_not_exact_earthquake_prediction','training_start':start.isoformat()}

def evaluate_forecast(forecast,catalog,now):
 start=datetime.fromisoformat(forecast['target_start']);end=datetime.fromisoformat(forecast['target_end'])
 if now<end:raise ValueError('Target interval has not ended; final evaluation is unavailable')
 observed=sorted([e for e in catalog if matches(e,forecast['scope'],start,end)],key=lambda e:e['id'])
 n=len(observed);mean=forecast['expected_count'];p=forecast['probability_at_least_one'];lo,hi=forecast['count_interval_95']
 return {'evaluated_at':now.isoformat(),'observation_snapshot':observed,'observed_count':n,'negative_log_score':float(-poisson.logpmf(n,mean)),
  'brier_at_least_one':(p-int(n>0))**2,'interval_covered':lo<=n<=hi,'interval':[lo,hi],
  'residual_count':n-mean,'catalog_revisions_may_change_outcome':True,'interpretation':'one_experiment_not_calibrated_accuracy',
  'adjustment':{'status':'proposed_only','message':'Inspect completeness, catalog revisions and multiple held-out intervals before changing any coefficient.',
   'automatic_parameter_change':False,'admin_approval_required':True}}
