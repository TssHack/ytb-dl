import asyncio
import json
import re
import shutil
from pathlib import Path
from quart import Quart, request, Response
import yt_dlp

app = Quart(__name__)

def get_clean_size(size_in_bytes):
    if size_in_bytes is None or size_in_bytes == 0:
        return "N/A"
    power = 1024
    n = 0
    power_labels = {0: 'B', 1: 'KB', 2: 'MB', 3: 'GB', 4: 'TB'}
    while size_in_bytes >= power and n < len(power_labels) - 1:
        size_in_bytes /= power
        n += 1
    return f"{size_in_bytes:.1f} {power_labels[n]}"

def get_quality_value(quality_str):
    if not isinstance(quality_str, str):
        return 0
    numbers = re.findall(r'\d+', quality_str)
    return int(numbers[0]) if numbers else 0

def run_yt_dlp_sync(url, options):
    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False)

@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
async def get_all_formats(path):
    url = request.args.get('url')
    if not url:
        error_response = json.dumps({"status": "failed", "error": "url parameter is required"}, indent=2)
        return Response(error_response, mimetype='application/json', status=400)

    cleaned_url = url.split('?')[0]
    
    try:
        source_cookie_path = Path(__file__).parent.parent / 'cookies.txt'
        temp_cookie_path = Path("/tmp") / 'cookies.txt'
        
        shutil.copy(source_cookie_path, temp_cookie_path)

        ydl_opts = {
            'cookiefile': str(temp_cookie_path),
            'no_cachedir': True,
            'quiet': True,
        }
        
        try:
            video_info = await asyncio.wait_for(
                asyncio.to_thread(run_yt_dlp_sync, cleaned_url, ydl_opts),
                timeout=20
            )
        except asyncio.TimeoutError:
            error_response = json.dumps({"status": "failed", "error": f"Function timed out on Vercel ( exceeded 20s limit )"}, indent=2)
            return Response(error_response, mimetype='application/json', status=504)

        formats_raw = video_info.get('formats', [])
        
        processed_formats = []
        for f in formats_raw:
            ext = f.get('ext')
            if not f.get('url') or 'storyboard' in f.get('format_note', '') or ext in ['webm', 'mhtml']:
                continue

            is_video = f.get('vcodec') != 'none'
            is_audio = f.get('acodec') != 'none'
            format_type = "video_audio_combined" if is_video and is_audio else "video_only" if is_video else "audio_only"
            quality = f.get('format_note') or f.get('resolution')
            processed_formats.append({
                "quality": quality,
                "size": get_clean_size(f.get('filesize') or f.get('filesize_approx')),
                "ext": ext,
                "url": f.get('url'),
                "type": format_type,
                "_filesize": f.get('filesize') or f.get('filesize_approx') or 0,
                "_quality_val": get_quality_value(quality)
            })

        def sort_key(item):
            has_video_priority = 2 if 'video' in item['type'] else 1
            quality = item['_quality_val']
            is_combined_priority = 1 if item['type'] == 'video_audio_combined' else 0
            filesize = item['_filesize']
            return (has_video_priority, quality, is_combined_priority, filesize)

        processed_formats.sort(key=sort_key, reverse=True)
        
        for f in processed_formats:
            del f["_filesize"]
            del f["_quality_val"]

        response_data = {
            "status": "success",
            "title": video_info.get('title'),
            "thumbnail": video_info.get('thumbnail'),
            "formats": processed_formats
        }

        json_output = json.dumps(response_data, indent=2, ensure_ascii=False)
        return Response(json_output, mimetype='application/json')

    except Exception as e:
        error_response = json.dumps({"status": "failed", "error": str(e)}, indent=2)
        return Response(error_response, mimetype='application/json', status=500)
