"""
CEA Curie Data MCP Server
A Model Context Protocol server for querying CEA Curie data stored in ElasticSearch.

Author: Saurav Kant Kumar
"""
#from mcp import tool, mcp_server
from elasticsearch import AsyncElasticsearch
from contextlib import asynccontextmanager
from datetime import timedelta
from mcp.server.fastmcp import FastMCP
from typing import Any, Optional, Dict, List
import json
import logging


logging.basicConfig(level=logging.INFO)  # Change to DEBUG for verbose output
logger = logging.getLogger(__name__)

mcp = FastMCP("logs_mcp")

# Constants
ES_HOST = "http://localhost:9200"
ES_INDEX = "cea_curie_jobs"

STATUS_MAP = {
    0: "failed",
    1: "completed",
    5: "cancelled",
}

async def seconds_to_hms(s: int) -> str:
    if s is None or s < 0:
        return "unknown"
    return str(timedelta(seconds=s))

async def avg(values: List[int]) -> Optional[float]:
    vals = [v for v in values if isinstance(v, (int, float)) and v >= 0]
    if not vals:
        return None
    return float(sum(vals)) / len(vals)    

@asynccontextmanager
async def get_es_client():
    """Context manager for Elasticsearch client."""
    client = AsyncElasticsearch([ES_HOST], request_timeout=60, max_retries=3, retry_on_timeout=True)
    try:
        yield client
    finally:
        await client.close()

 
# Elasticsearch helper function
# async def query_elasticsearch(query: dict) -> dict[str, Any] | None:

#     """Makes a request to Elasticsearch with proper error handling."""
#     print(f"Sending query to Elasticsearch: {json.dumps(query)}")

#     # Use context manager
#     async with get_es_client() as client:
#         try:
#             response = await client.search(index=ES_INDEX,body=query)
#             return response
#         except Exception as e:
#             print(f"Error querying Elasticsearch: {e}")
#             return None


async def query_elasticsearch(query_body: dict) -> dict[str, Any] | None:
    """Makes a request to Elasticsearch with proper error handling."""

    print(f"Sending query to Elasticsearch: {json.dumps(query_body, indent=2)}")

    async with get_es_client() as client:
        try:
            search_kwargs = {}

            if "query" in query_body:
                search_kwargs["query"] = query_body["query"]

            if "sort" in query_body:
                search_kwargs["sort"] = query_body["sort"]

            if "size" in query_body:
                search_kwargs["size"] = query_body["size"]

            if "aggs" in query_body:
                search_kwargs["aggs"] = query_body["aggs"]

            response = await client.search(
                index=ES_INDEX,
                **search_kwargs
            )

            return response

        except Exception as e:
            print(f"Error querying Elasticsearch: {repr(e)}")
            #return None
            raise    



@mcp.tool("latest_jobs_by_user")
async def get_latest_jobs_by_user(user_id: int, size: int = 10) -> str:
    """
    Args:
        user_id: numeric user identifier
        size: number of jobs to return
    Returns:
        `size` latest jobs for a specified user.
    """
    query = {
        "query": {
            "term":{
                "user_id": user_id
            }
        },
        "sort":[
            {"submit_time": {"order": "desc"}}
        ],
        "size": size
    }
    response = await query_elasticsearch(query)
    if not response:
        return json.dumps({"error":"Unable to query ElasticSearch"}, indent=2)

    results = []
    for hit in response["hits"]["hits"]:
        results.append(hit["_source"])

    return json.dumps({
        "latest_jobs_by_user": results
    }, indent=2)        

#===============================================================================
#Job level tools
#  1. get_job_details
#  2. get_job_status
#  3. get_job_runtime
#=============================================================================== 
@mcp.tool("get_job_details")
async def get_job_details(job_id: int) -> str:
    """
    Retrieve complete details for a specific HPC job using its job_id.

    Args:
        job_id: numeric job identifier

    Returns:
        JSON string containing job details if found, otherwise a structured error message.
    """

    # Validate job_id
    if job_id is None:
        return json.dumps(
            {
                "error": "Missing job_id. Please provide a valid non-negative integer job_id."
            },
            indent=2,
        )

    try:
        job_id = int(job_id)
    except (TypeError, ValueError):
        return json.dumps(
            {
                "error": "Invalid job_id. job_id must be an integer.",
                "job_id": str(job_id),
            },
            indent=2,
        )

    if job_id < 0:
        return json.dumps(
            {
                "error": "Invalid job_id. job_id must be a non-negative integer.",
                "job_id": job_id,
            },
            indent=2,
        )

    query = {
        "query": {
            "term": {
                "job_id": job_id
            }
        },
        "size": 1
    }

    try:
        response = await query_elasticsearch(query)
    except Exception as e:
        return json.dumps(
            {
                "error": "Failed to query Elasticsearch.",
                "job_id": job_id,
                "exception": str(e),
            },
            indent=2,
        )

    if not response:
        return json.dumps(
            {
                "error": "Unable to query Elasticsearch.",
                "job_id": job_id,
            },
            indent=2,
        )

    hits = response.get("hits", {}).get("hits", [])

    if not hits:
        return json.dumps(
            {
                "error": f"Job {job_id} not found.",
                "job_id": job_id,
                "job_details": None,
            },
            indent=2,
        )

    return json.dumps(
        {
            "job_id": job_id,
            "job_details": hits[0].get("_source", {}),
        },
        indent=2,
    )


@mcp.tool("get_job_status") 
async def get_job_status(job_id: int) -> str:
    """
    Args:
        job_id: numeric job identifier
    Returns:
        job_id, status_code, status_meaning for a specified job id.
    """

    response = await get_job_details(job_id)
    try:
        payload = json.loads(response)
    except Exception as e:
        return json.dumps({"error":"Unable to parse response"}, indent=2)

    doc = payload.get("job_details")
    if not doc:
        return json.dumps(payload if "error" in payload else {"error":f"Job {job_id} not found"}, indent=2)
    
    return json.dumps({
        "job_id": doc.get("job_id", job_id),
        "status_code": doc.get("status"),
        "status_meaning": STATUS_MAP.get(doc.get("status"), "Unknown")
    }, indent=2)



@mcp.tool("get_job_runtime")
async def get_job_runtime(job_id: int) -> str:
    """
    Args:
        job_id: numeric job identifier
    Returns:
        runtime for a specified job both in seconds and HH:MM:SS format.
    """
    response = await get_job_details(job_id)
    try:
        payload = json.loads(response)
    except Exception as e:
        return json.dumps({"error":"Unable to parse response"}, indent=2)

    doc = payload.get("job_details")
    if not doc:
        return json.dumps(payload if "error" in payload else {"error":f"Job {job_id} not found"}, indent=2)
    
    return json.dumps({
        "job_id": doc.get("job_id", job_id),
        "runtime_seconds": doc.get("run_time"),
        "runtime_hms": await seconds_to_hms(doc.get("run_time"))
    }, indent=2)

#===============================================================================
# Outlier tools
#  1. summarize_outlier
#=============================================================================== 
@mcp.tool("summarize_outlier")
async def summarize_outlier(job_id: int, sample_size: int = 500) -> str:
    """
    This tool is used to summarize the outlier detection for a specified job id.
    - run_time > 2x user's average run_time
    - wait_time > 2x user's average wait_time
    - include user's recent failure rate

    Args:
        job_id: numeric job identifier
        sample_size: number of samples to use for outlier detection
    Returns:
        summary of outlier detection for a specified job id.
    """
    response = await get_job_details(job_id)

    try:
        payload = json.loads(response)
    except Exception as e:
        return json.dumps({"error":"Unable to parse response"}, indent=2)

    job = payload.get("job_details")
    if not job:
        return json.dumps(payload if "error" in payload else {"error":f"Job {job_id} not found"}, indent=2)
    
    user_id = job.get("user_id")

    if user_id is None:
        return json.dumps({"error":f"user_id not found for job {job_id}"}, indent=2)
    
    # Get recent jobs for that user
    recent = await get_latest_jobs_by_user(user_id, sample_size)
    if not recent:
        return json.dumps({"warning":f"No recent jobs for user {user_id}, job: {job_id}"}, indent=2)
    
    try:
        payload = json.loads(recent)
    except Exception as e:
        return json.dumps({"error":"Unable to parse response"}, indent=2)   

    docs = payload.get("latest_jobs_by_user")   

    # Compute Averages
    average_runtime = await avg([doc.get("run_time", -1) for doc in docs])
    average_waittime = await avg([doc.get("wait_time", -1) for doc in docs])

    # Compute Failure Rate(status = 1 represents completed, status != 1 represents failure/cancel)
    total = len(docs)
    failures = sum(1 for doc in docs if doc.get("status") != 1)
    failure_rate = failures / total if total else None
    
    current_runtime = job.get("run_time", -1)
    current_waittime = job.get("wait_time", -1)

    over2x_runtime = (current_runtime is not None and average_runtime is not None and current_runtime >= 0 and current_runtime > 2.0 * average_runtime)
    over2x_waittime = (current_waittime is not None and average_waittime is not None and current_waittime >= 0 and current_waittime > 2.0 * average_waittime)

    return json.dumps({
        "job_id": job_id,
        "user_id": user_id,
        "run_time_seconds": current_runtime,
        "run_time_hms": await seconds_to_hms(current_runtime),
        "wait_time_seconds": current_waittime,
        "wait_time_hms": await seconds_to_hms(current_waittime),
        "user_avg_run_time": average_runtime,
        "user_avg_wait_time": average_waittime,
        "user_failure_rate": failure_rate,
        "runtime_over_2x_user_avg": bool(over2x_runtime),
        "wait_time_over_2x_user_avg": bool(over2x_waittime)
    }, indent=2)

#========================================================================
# User level tools
# 1. jobs exceeding 2x average runtime
# 2. users with high failure rate
# 3. users with high delay
#========================================================================  
@mcp.tool("jobs_exceeding_twice_the_average_runtime")
async def jobs_exceeding_2x_avg(user_id: int, sample_size: int = 1000, limit: int = 50) -> str:
    """
    Find latest jobs for a user where run_time > 2x the user's average run_time 
    """
    recent = await get_latest_jobs_by_user(user_id, size=sample_size)
    if not recent:
        return json.dumps({"user_id": user_id, "outlier": []}, indent=2)

    try:
        payload = json.loads(recent)
    except Exception as e:
        return json.dumps({"error":"Unable to parse response"}, indent=2)   

    docs = payload.get("latest_jobs_by_user")   

    # Compute Averages
    average_runtime = await avg([doc.get("run_time", -1) for doc in docs])
    
    if average_runtime is None:
        return json.dumps(
            {
                "user_id": user_id,
                "outliers": [],
                "note": "No valid run_time values to compute average."
            },
            indent=2,
        )

    outliers = []

    for doc in docs:
        if isinstance(doc.get("run_time"), int) and doc["run_time"] >= 0 and doc["run_time"] > 2.0 * average_runtime:
            outliers.append({
                "job_id": doc.get("job_id"),
                "run_time_seconds": doc.get("run_time"),
                "run_time_hms": await seconds_to_hms(doc.get("run_time")),
                "user_avg_run_time": average_runtime,
                "submit_time": doc.get("submit_time"),
                "allocated_processors": doc.get("allocated_processors"),
                "requested_processors": doc.get("requested_processors"),
                "status": doc.get("status"),
            })

    outliers = outliers[:limit]
    return json.dumps({"user_id": user_id, "outliers": outliers, "avg_run_time": average_runtime}, indent=2)

@mcp.tool("users_with_high_failure_rate")
async def users_with_high_failure_rate(min_jobs: int = 50, fail_rate_threshold: float = 0.2, top_k: int = 50) -> str:
    """
    Use aggregation to compute failure rate per user(status != 1).
    Return users with failure_rate >= threshold and at least min_jobs in the sample.
    """

    query = {
        "size": 0,
        "aggs": {
            "by_user": {
                "terms": {"field": "user_id", "size": 10000},
                "aggs": {
                    "total": {"value_count": {"field": "job_id"}},
                    "fail_docs": {
                        "filter": {
                            "bool": {
                                "must_not": [{"term": {"status": 1}}]
                            }
                        }
                    }
                }
            }
        }
    }

    response = await query_elasticsearch(query)
    if not response:
        return json.dumps({"error":"Unable to query ElasticSearch"}, indent=2)

    results = []
    for bucket in response["aggregations"]["by_user"]["buckets"]:
        total_jobs = bucket.get("total", {}).get("value", 0)
        failed_jobs = bucket.get("fail_docs", {}).get("doc_count", 0)
        if total_jobs >= min_jobs:
            failure_rate = failed_jobs / total_jobs if total_jobs else 0.0
            if failure_rate >= fail_rate_threshold:
                results.append({
                    "user_id": bucket["key"],
                    "total_jobs": total_jobs,
                    "failed_jobs": failed_jobs,
                    "failure_rate": failure_rate 
                })

    # Order the results first by failure rate (highest to lowest), then by job count (highest to lowest).
    results.sort(key=lambda x: (x["failure_rate"], x["total_jobs"]), reverse=True)  
    return json.dumps({"threshold": fail_rate_threshold, "min_jobs": min_jobs, "users": results[:top_k]}, indent=2)        

@mcp.tool("users_with_high_wait_time")
async def users_with_high_delay(min_jobs: int = 50, wait_multiplier: float = 2.0, top_k: int = 50) -> str:
    """
    Users whose average wait_time is greater than wait_multiplier x global average wait_time.
    """

    query = {
        "size": 0,
        "aggs": {
            "global_avg_wait": {"avg": {"field": "wait_time"}},
            "by_user": {
                "terms": {"field": "user_id", "size": 100000},
                "aggs": {"avg_wait": {"avg": {"field": "wait_time"}}, "total": {"value_count": {"field": "job_id"}}}
            }
        }
    }

    response = await query_elasticsearch(query)
    if not response:
        return json.dumps({"error":"Unable to query ElasticSearch"}, indent=2)

    global_avg_wait_time = response["aggregations"]["global_avg_wait"]["value"]
    results = []

    for bucket in response["aggregations"]["by_user"]["buckets"]:
        avg_wait_time = bucket["avg_wait"]["value"]
        total_jobs = bucket["total"]["value"]

        if total_jobs >= min_jobs and avg_wait_time is not None and global_avg_wait_time is not None:
            if avg_wait_time > wait_multiplier * global_avg_wait_time:
                results.append({
                    "user_id": bucket["key"],
                    "total_jobs": total_jobs,
                    "avg_wait_time": avg_wait_time,
                    "global_avg_wait_time": global_avg_wait_time,
                    "ratio": avg_wait_time / global_avg_wait_time if global_avg_wait_time > 0 else None
                })

    results.sort(key=lambda x : x["ratio"] or 0.0, reverse=True) 
    return json.dumps({"wait_multiplier": wait_multiplier, "min_jobs": min_jobs, "users": results[:top_k]}, indent=2)        

if __name__ == "__main__":
    mcp.run()

