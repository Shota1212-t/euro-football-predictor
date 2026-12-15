"""本番モデルの評価情報API。

オンデマンド予測エンドポイントは置かない。予測は日次パイプラインで
生成してJSON配信しており、frontendも評価情報しか使わない。
推論用依存関係（joblib / LightGBM / pandas）を本番APIに載せると
サーバーレスのサイズと起動時間を圧迫し、公開POSTの濫用対策も必要になる。
ローカル推論は ml.predict.Predictor を直接使う。
"""
from fastapi import APIRouter, HTTPException
from .. import data_store as ds

router = APIRouter(prefix="/api/v1/model", tags=["model"])


@router.get("/performance")
def performance():
    perf = ds.get_model_performance()
    if perf is None:
        raise HTTPException(
            404,
            "モデル精度データがありません。"
            "python scripts/update_model_performance.py を実行してください。",
        )
    return perf
