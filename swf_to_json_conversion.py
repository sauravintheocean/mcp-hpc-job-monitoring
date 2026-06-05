import json
 
def parse_swf_line(line):
    fields = list(map(int, line.strip().split()))
    return {
        "job_id": fields[0],
        "submit_time": fields[1],
        "wait_time": fields[2],
        "run_time": fields[3],
        "allocated_processors": fields[4],
        "avg_cpu_time_used": fields[5],
        "used_memory_kb": fields[6],
        "requested_processors": fields[7],
        "requested_time": fields[8],
        "requested_memory": fields[9],
        "status": fields[10],
        "user_id": fields[11],
        "group_id": fields[12],
        "executable_id": fields[13],
        "queue_id": fields[14],
        "partition_id": fields[15],
        "preceding_job_id": fields[16],
        "think_time": fields[17]
    }
 
def swf_to_json(input_path, output_path):
    with open(input_path, "r") as infile, open(output_path, "w") as outfile:
        for line in infile:
            if line.startswith(";") or not line.strip():
                continue  # skip comments and empty lines
            record = parse_swf_line(line)
            json.dump(record, outfile)
            outfile.write("\n")
 
swf_to_json("cea_logs/CEA-Curie-2011-2.1-cln.swf", "cea_logs/curie_jobs.jsonl")

 