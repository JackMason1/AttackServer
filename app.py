from flask import Flask, render_template, send_from_directory, request, redirect, url_for, abort, jsonify, Response
import os
import datetime
import google.generativeai as genai
import re
import ssl
import mimetypes
from urllib.parse import urlparse # <-- IMPORTED URLPARSE

mimetypes.add_type('application/x-httpd-php', '.php')

app = Flask(__name__)
UPLOAD_FOLDER = 'hosted_files'
LOG_FILE = 'access.log' 
API_KEY_FILE = 'gemini_api_key.txt'

SYSTEM_PROMPT_FILE = 'system_prompt.txt'

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

# ---vvv--- NEW HELPER FUNCTION ---vvv---
def _sanitize_and_validate_path(raw_path):
    """
    Parses a raw path (which may be a URL), sanitizes it, and validates
    that it is a safe path within the UPLOAD_FOLDER.
    Returns the absolute, safe path or aborts if invalid.
    """
    # 1. Parse the raw input as a URL to strip any query strings or fragments
    parsed_url = urlparse(raw_path)
    filename = parsed_url.path

    # 2. Sanitize filename: remove leading slash if present
    if filename.startswith('/'):
        filename = filename[1:]

    # 3. Construct the full path and ensure it's within the UPLOAD_FOLDER
    full_path = os.path.join(UPLOAD_FOLDER, filename)
    normalized_path = os.path.normpath(full_path)
    abs_upload_folder = os.path.abspath(UPLOAD_FOLDER)
    abs_file_path = os.path.abspath(normalized_path)

    # 4. Perform the security check to prevent path traversal
    # os.path.commonpath is a reliable way to check for this
    if os.path.commonpath([abs_file_path, abs_upload_folder]) != abs_upload_folder:
        abort(400, 'Invalid filename or path traversal attempt.')

    return abs_file_path
# ---^^^--- END OF NEW HELPER FUNCTION ---^^^---


def get_api_key():
    if os.path.exists(API_KEY_FILE):
        with open(API_KEY_FILE, 'r') as f:
            return f.read().strip()
    return None

def get_system_prompt():
    if os.path.exists(SYSTEM_PROMPT_FILE):
        with open(SYSTEM_PROMPT_FILE, 'r') as f:
            return f.read().strip()
    return None

@app.before_request
def log_request_before():
    if request.path == url_for('view_logs') or request.path == url_for('settings') or request.path.startswith('/static/') or request.path == '/ai-generate':
        return
    with open(LOG_FILE, 'a') as f:
        f.write(f"{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}|{request.remote_addr}|{request.method}|{request.path}\n")

@app.route('/', methods=['GET', 'POST'])
def index():
    if request.method == 'POST':
        raw_filename = request.form['filename']
        content = request.form['content']

        # ---vvv--- MODIFIED SECTION ---vvv---
        # Use the new helper function to get a safe, absolute path
        safe_abs_path = _sanitize_and_validate_path(raw_filename)
        
        # Create any necessary subdirectories
        os.makedirs(os.path.dirname(safe_abs_path), exist_ok=True)
        
        with open(safe_abs_path, 'w') as f:
            f.write(content)
        # ---^^^--- END OF MODIFIED SECTION ---^^^---
            
        return redirect(url_for('index'))
    files = []
    for root, dirs, filenames in os.walk(UPLOAD_FOLDER):
        for filename in filenames:
            relative_path = os.path.relpath(os.path.join(root, filename), UPLOAD_FOLDER)
            files.append(relative_path)
    api_key_exists = get_api_key() is not None
    return render_template('index.html', files=files, api_key_exists=api_key_exists)

@app.route('/<path:filename>')
def serve_file(filename):
    safe_abs_path = _sanitize_and_validate_path(filename)
    if not os.path.exists(safe_abs_path):
        abort(404)
    with open(safe_abs_path, 'r') as f:
        content = f.read()
    return Response(content, mimetype='text/plain')

@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return redirect(url_for('index'))
    file = request.files['file']
    if file.filename == '':
        return redirect(url_for('index'))
    if file:
        filename = file.filename
        safe_abs_path = _sanitize_and_validate_path(filename)
        file.save(safe_abs_path)
        return redirect(url_for('index'))

@app.route('/edit/<path:filename>', methods=['GET', 'POST'])
def edit_file(filename):
    # ---vvv--- MODIFIED SECTION ---vvv---
    # Flask URL-decodes path variables, so a '?' can be passed as '%3F'.
    # We must sanitize it here as well.
    safe_abs_path = _sanitize_and_validate_path(filename)
    
    if not os.path.exists(safe_abs_path):
        abort(404)
    # ---^^^--- END OF MODIFIED SECTION ---^^^---

    if request.method == 'POST':
        content = request.form['content']
        with open(safe_abs_path, 'w') as f:
            f.write(content)
        return redirect(url_for('index'))

    with open(safe_abs_path, 'r') as f:
        content = f.read()
    
    # We need the relative path for the template rendering
    relative_path = os.path.relpath(safe_abs_path, os.path.abspath(UPLOAD_FOLDER))
    api_key_exists = get_api_key() is not None
    return render_template('edit.html', filename=relative_path, content=content, api_key_exists=api_key_exists)

@app.route('/delete/<path:filename>', methods=['POST'])
def delete_file(filename):
    # ---vvv--- MODIFIED SECTION ---vvv---
    # Also sanitize here for consistency and security.
    safe_abs_path = _sanitize_and_validate_path(filename)

    if not os.path.exists(safe_abs_path):
        abort(404)
        
    os.remove(safe_abs_path)
    # ---^^^--- END OF MODIFIED SECTION ---^^^---
    return redirect(url_for('index'))

@app.route('/logs', methods=['GET', 'POST'])
def view_logs():
    if request.method == 'POST':
        open(LOG_FILE, 'w').close()
        return redirect(url_for('view_logs'))
    with open(LOG_FILE, 'r') as f:
        logs = [line.strip().split('|') for line in f.readlines() if line.strip()]
    return render_template('logs.html', logs=logs)

@app.route('/settings', methods=['GET', 'POST'])
def settings():
    if request.method == 'POST':
        if 'remove_api_key' in request.form:
            if os.path.exists(API_KEY_FILE):
                os.remove(API_KEY_FILE)
            return redirect(url_for('settings'))
        
        api_key = request.form['api_key']
        if api_key: # Only write if API key is provided
            with open(API_KEY_FILE, 'w') as f:
                f.write(api_key)
        
        system_prompt = request.form['system_prompt']
        with open(SYSTEM_PROMPT_FILE, 'w') as f:
            f.write(system_prompt)

        return redirect(url_for('settings'))
    
    api_key_set = get_api_key() is not None
    system_prompt = get_system_prompt()
    return render_template('settings.html', api_key_set=api_key_set, system_prompt=system_prompt)

@app.route('/ai-generate', methods=['POST'])
def ai_generate():
    api_key = get_api_key()
    if not api_key:
        return jsonify({'error': 'API key not configured'}), 400

    genai.configure(api_key=api_key)
    
    system_prompt = get_system_prompt()
    model = genai.GenerativeModel('gemini-2.0-flash', system_instruction=system_prompt)

    prompt = request.json['prompt']
    content = request.json.get('content', '')

    response = model.generate_content(f"{prompt}\n\n{content}")

    # Clean the response to remove markdown
    cleaned_text = re.sub(r'```[a-zA-Z]*\n?|```', '', response.text)

    return jsonify({'generated_content': cleaned_text})

if __name__ == '__main__':
    # Create an SSL context to serve over HTTPS
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    
    # Load the self-signed certificate and private key.
    # Make sure 'cert.pem' and 'key.pem' are in the same directory as your app.py
    # or provide the full path.
    try:
        context.load_cert_chain('certs/cert.pem', 'certs/key.pem')
    except FileNotFoundError:
        print("="*60)
        print("ERROR: Certificate (cert.pem) or key (key.pem) not found in 'certs/' directory.")
        print("Please generate them using the instructions provided.")
        print("="*60)
        exit()

    # Run the app with the SSL context on your specified port
    app.run(debug=True, host='127.0.0.1', port=443, ssl_context=context)
