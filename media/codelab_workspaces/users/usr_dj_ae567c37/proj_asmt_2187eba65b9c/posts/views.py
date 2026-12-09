import json
from django.http import HttpResponse, JsonResponse
from django.utils.text import slugify
from .models import Post


def blog_home(request):
    html = '''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>BlogPlatform — Discover Stories</title>
  <style>
    body { margin: 0; font-family: system-ui, sans-serif; background: #0b0f19; color: #e2e8f0; }
    header { display: flex; justify-content: space-between; align-items: center; padding: 14px 24px; background: #111827; border-bottom: 1px solid #1f2937; }
    .brand { font-weight: 800; color: #a78bfa; font-size: 18px; }
    .btn { background: #7c3aed; color: #fff; border: 0; padding: 8px 14px; border-radius: 8px; font-weight: 600; cursor: pointer; }
    .wrap { max-width: 820px; margin: 24px auto; padding: 0 20px; }
    .card { background: #111827; border: 1px solid #1f2937; border-radius: 12px; padding: 16px; margin-bottom: 12px; }
    input, textarea { width: 100%; box-sizing: border-box; background: #0b0f19; border: 1px solid #334155; color: #fff; padding: 9px 11px; border-radius: 8px; margin-bottom: 10px; }
    .status { font-size: 13px; margin-top: 8px; }
  </style>
</head>
<body>
  <header>
    <div class="brand">BlogPlatform</div>
    <button class="btn" onclick="document.getElementById('composer').scrollIntoView()">+ Write</button>
  </header>
  <div class="wrap">
    <h2>Discover Stories</h2>
    <div id="composer" class="card">
      <h3 style="margin-top:0">Write a New Post</h3>
      <input id="title" placeholder="Post title (e.g. Distributed Caching)" />
      <textarea id="content" rows="3" placeholder="Write your story content..."></textarea>
      <input id="author_email" placeholder="Author email (e.g. john@example.com)" />
      <button class="btn" onclick="createPost()">Publish Post</button>
      <div id="feedback" class="status"></div>
    </div>
    <div id="posts">Loading posts...</div>
  </div>
  <script>
    async function loadPosts() {
      const res = await fetch('api/posts/');
      const data = await res.json();
      const box = document.getElementById('posts');
      if (!data.posts || data.posts.length === 0) {
        box.innerHTML = '<div class="card">No posts yet. Click Publish Post above to reproduce or test the fix.</div>';
        return;
      }
      box.innerHTML = data.posts.map(p =>
        `<div class="card"><strong>${p.title}</strong> <small style="color:#94a3b8">/${p.slug}</small><p style="margin:6px 0 0;color:#cbd5e1">${p.content}</p></div>`
      ).join('');
    }
    async function createPost() {
      const fb = document.getElementById('feedback');
      fb.textContent = 'Submitting POST api/posts/...';
      try {
        const res = await fetch('api/posts/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            title: document.getElementById('title').value,
            content: document.getElementById('content').value,
            author_email: document.getElementById('author_email').value
          })
        });
        const txt = await res.text();
        fb.style.color = res.status === 201 ? '#34d399' : '#f87171';
        fb.textContent = `HTTP ${res.status}: ${txt.slice(0, 180)}`;
        if (res.ok) loadPosts();
      } catch (e) {
        fb.style.color = '#f87171';
        fb.textContent = 'Request failed: ' + e;
      }
    }
    loadPosts();
  </script>
</body>
</html>'''
    return HttpResponse(html)


def posts_collection(request):
    if request.method == "GET":
        rows = list(Post.objects.values("id", "title", "slug", "content", "author_email", "is_published"))
        return JsonResponse({"status": True, "posts": rows}, status=200)

    if request.method == "POST":
        # BUG 1: Only reads request.POST; JSON payloads (application/json) get empty title/content.
        title = request.POST.get("title", "")
        content = request.POST.get("content", "")
        author_email = request.POST.get("author_email", "")

        # BUG 2: Missing validation — blank title/content should return 400 Bad Request with {"status": False, "error": ...}.
        # BUG 3: Duplicate titles collide on Post.slug unique constraint instead of generating a unique suffix!
        post = Post.objects.create(
            title=title,
            slug=slugify(title),
            content=content,
            author_email=author_email,
        )

        # BUG 4: Returns 200 instead of 201 Created!
        return JsonResponse(
            {
                "status": True,
                "post": {
                    "id": post.id,
                    "title": post.title,
                    "slug": post.slug,
                    "content": post.content,
                    "author_email": post.author_email,
                },
            },
            status=200,
        )

    return JsonResponse({"status": False, "error": "Method not allowed"}, status=405)
