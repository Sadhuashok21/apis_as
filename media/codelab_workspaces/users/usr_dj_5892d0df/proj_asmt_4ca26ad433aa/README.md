# Blog Platform (Django): Post Creation

## Overview
This is a blogging platform where users can discover, read, and share blog posts.

However, users are unable to create and publish new blog posts cleanly via **Write Post** or `POST /api/posts/`. Your task is to fix the backend issue in `posts/views.py`.

## Expected API Behavior

### `POST /api/posts/`
Creates a new blog post and returns HTTP **201 Created**.

#### Request Body (`application/json` or form-data)
```json
{
  "title": "System Design Caching",
  "content": "Write-through vs write-behind cache patterns.",
  "author_email": "sde@amazon.test"
}
```

#### Responses
- **201 Created**: `{"status": true, "post": {"id", "title", "slug", "content", "author_email"}}`
- **400 Bad Request**: when `title` or `content` is blank/missing -> `{"status": false, "error": "..."}`
- **Unique Slugs**: duplicate titles must auto-generate a unique slug (e.g. `distributed-locks-2`) instead of failing with `IntegrityError`.

### `GET /api/posts/`
Returns HTTP **200 OK** with `{"status": true, "posts": [...]}`.
