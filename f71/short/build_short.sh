#!/bin/bash
# Builds the QA-approved Ames Short (9:16, 47.1s) from preview/case_full.mp4. Free tools only (ffmpeg).
set -e
S=preview/case_full.mp4
ffmpeg -y -loglevel error -ss 1.0 -i $S -frames:v 1 -vf "crop=1280:275:0:0" preview/ban.png
ffmpeg -y -loglevel error -ss 3.1 -i $S -frames:v 1 preview/clean.png
ffmpeg -y -loglevel error -i $S -loop 1 -t 3.0 -i preview/clean.png -i preview/ban.png -t 47.1 -filter_complex "[1:v]fps=25,format=yuv420p[c];[0:v]trim=start=3.0,setpts=PTS-STARTPTS,format=yuv420p[r];[c][r]concat=n=2:v=1:a=0[src];[src]split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=30:5[bg];[b]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2[m];[2:v]scale=1000:-2[ban];[m][ban]overlay=40:380:enable='lt(t,2.4)',setsar=1[v]" -map "[v]" -map 0:a -c:v libx264 -crf 22 -c:a aac -b:a 128k -movflags +faststart preview/short.mp4
ffprobe -v error -show_entries stream=width,height,duration -of csv=p=0 preview/short.mp4
md5sum $S
