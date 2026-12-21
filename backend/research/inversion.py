"""Weighted linear slip inversion using externally supplied physical Green functions.

No numerical geometry or LLM output can substitute for the Green matrix.
"""
from pydantic import BaseModel,ConfigDict,Field,model_validator
import numpy as np

class SlipInput(BaseModel):
 model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
 observation_mm:list[float]=Field(min_length=3,max_length=600)
 sigma_mm:list[float]=Field(min_length=3,max_length=600)
 green_mm_per_meter:list[list[float]]=Field(min_length=3,max_length=600)
 patch_ids:list[str]=Field(min_length=1,max_length=100)
 green_source:str=Field(min_length=10,max_length=1000)
 observation_source:str=Field(min_length=10,max_length=1000)
 reference_frame:str=Field(min_length=3,max_length=100)
 epoch:str=Field(min_length=5,max_length=100)
 regularization:float=Field(default=0,ge=0,le=100000)
 @model_validator(mode='after')
 def dimensions(self):
  n=len(self.observation_mm);p=len(self.patch_ids)
  if len(set(self.patch_ids))!=p or len(self.sigma_mm)!=n or len(self.green_mm_per_meter)!=n or any(len(row)!=p for row in self.green_mm_per_meter):raise ValueError('Observation, error and Green matrix dimensions must agree')
  if any(s<=0 or not np.isfinite(s) for s in self.sigma_mm):raise ValueError('Positive observation standard errors required')
  if not np.isfinite(self.observation_mm).all() or not np.isfinite(self.green_mm_per_meter).all():raise ValueError('All physical inputs must be finite')
  return self

def invert_slip(body):
 g=np.asarray(body.green_mm_per_meter);d=np.asarray(body.observation_mm);sigma=np.asarray(body.sigma_mm)
 a=g/sigma[:,None];b=d/sigma;rank=int(np.linalg.matrix_rank(a));p=len(body.patch_ids)
 if rank<p:raise ValueError('Physical Green matrix is rank-deficient; patches cannot be resolved')
 matrix=a.T@a+body.regularization*np.eye(p)
 if np.linalg.cond(matrix)>1e12:raise ValueError('Ill-conditioned inversion; revise physical inputs')
 covariance=np.linalg.solve(matrix,np.eye(p));slip=covariance@(a.T@b);prediction=g@slip;residual=d-prediction
 # Propagate supplied measurement errors; regularization is a protected prior penalty.
 measurement_covariance=covariance@(a.T@a)@covariance
 return {'status':'experimental_supplied_physical_operator','patches':[{'id':identity,'slip_m':float(slip[i]),'measurement_standard_error_m':float(np.sqrt(max(0,measurement_covariance[i,i])))} for i,identity in enumerate(body.patch_ids)],
 'predicted_displacement_mm':prediction.tolist(),'residual_mm':residual.tolist(),'weighted_residual_norm':float(np.linalg.norm(residual/sigma)),
 'rank':rank,'provenance':body.model_dump(),'method':'weighted_linear_tikhonov_slip_v1',
 'uncertainty':'measurement_errors_only_excludes_Green_operator_and_geometry_uncertainty',
 'operator_validation':'supplied_by_administrator_not_independently_verified','asperities_inferred':False,'forecast_available':False}
