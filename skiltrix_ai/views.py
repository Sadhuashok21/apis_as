from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .crawler import SkilTrixWebsiteCrawler
from .document_processor import ingest_admin_article
from .embeddings import get_embedding_config, index_knowledge_chunks
from .generator import answer_with_skiltrix_rag
from .ingestion import process_pending_crawled_pages, sync_local_skiltrix_sources
from .models import (
    AIConversation,
    AIMessage,
    AIUsageLog,
    AIUserFeedback,
    AdminKnowledgeArticle,
    CodeExample,
    CrawlJob,
    CrawledPage,
    EmbeddingRecord,
    FAQKnowledge,
    IndexingJob,
    KnowledgeChunk,
    KnowledgeVersionHistory,
    TrainingJob,
    UnansweredQuestion,
    VerifiedQA,
    hash_text,
)
from .serializers import (
    AdminKnowledgeArticleSerializer,
    KnowledgeVersionHistorySerializer,
    TrainingJobSerializer,
    UnansweredQuestionSerializer,
    VerifiedQASerializer,
    validate_uploaded_knowledge_file,
)


def _get_session_key(request) -> str:
    if hasattr(request, "session"):
        if not request.session.session_key:
            request.session.create()
        return str(request.session.session_key or "")
    return ""


def _is_admin_user(user) -> bool:
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return True
    role = str(getattr(user, "role", "") or "").lower()
    return role in ("admin", "super_admin", "super admin", "moderator")


class IsSkilTrixAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        return _is_admin_user(request.user)


class SkilTrixAIChatThrottle(ScopedRateThrottle):
    scope = "assessment_run"


class SkilTrixAIChatView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [SkilTrixAIChatThrottle]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        question = (data.get("question") or data.get("prompt") or data.get("message") or "").strip()
        if not question:
            return Response({"status": False, "error": "Question cannot be empty."}, status=status.HTTP_400_BAD_REQUEST)

        conv_id = (data.get("conversation_id") or "").strip()
        category = (data.get("category") or "").strip()
        programming_language = (data.get("programming_language") or "").strip()

        user = request.user if getattr(request.user, "is_authenticated", False) else None
        session_key = _get_session_key(request)

        conversation = None
        if conv_id:
            qs = AIConversation.objects.filter(conversation_id=conv_id)
            if user:
                conversation = qs.filter(user=user).first() or qs.filter(session_key=session_key).first()
            else:
                conversation = qs.filter(session_key=session_key).first()

        try:
            result = answer_with_skiltrix_rag(
                question=question,
                conversation=conversation,
                user=user,
                session_key=session_key,
                category=category,
                programming_language=programming_language,
            )
            return Response(result, status=status.HTTP_200_OK)
        except Exception as exc:
            return Response({"status": False, "error": str(exc)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class SkilTrixAIConversationListView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        user = request.user if getattr(request.user, "is_authenticated", False) else None
        session_key = _get_session_key(request)

        if user:
            qs = AIConversation.objects.filter(user=user, is_archived=False)
        elif session_key:
            qs = AIConversation.objects.filter(session_key=session_key, is_archived=False)
        else:
            qs = AIConversation.objects.none()

        conversations = [
            {
                "conversation_id": c.conversation_id,
                "title": c.title,
                "created_at": timezone.localtime(c.created_at).strftime("%Y-%m-%d %H:%M:%S") if c.created_at else "",
                "updated_at": timezone.localtime(c.updated_at).strftime("%Y-%m-%d %H:%M:%S") if c.updated_at else "",
            }
            for c in qs[:40]
        ]
        return Response({"status": True, "conversations": conversations})


class SkilTrixAIConversationDetailView(APIView):
    permission_classes = [permissions.AllowAny]

    def _get_conv(self, request, conversation_id: str):
        user = request.user if getattr(request.user, "is_authenticated", False) else None
        session_key = _get_session_key(request)
        qs = AIConversation.objects.filter(conversation_id=conversation_id)
        if _is_admin_user(user):
            return qs.first()
        if user:
            return qs.filter(user=user).first() or qs.filter(session_key=session_key).first()
        if session_key:
            return qs.filter(session_key=session_key).first()
        return None

    def get(self, request, conversation_id: str):
        conv = self._get_conv(request, conversation_id)
        if not conv:
            return Response({"status": False, "error": "Conversation not found."}, status=status.HTTP_404_NOT_FOUND)

        msgs = []
        for m in conv.messages.prefetch_related("sources").all():
            msgs.append({
                "message_id": m.message_id,
                "role": m.role,
                "content": m.content,
                "is_grounded": m.is_grounded,
                "confidence_score": m.confidence_score,
                "latency_ms": m.latency_ms,
                "created_at": timezone.localtime(m.created_at).strftime("%Y-%m-%d %H:%M:%S") if m.created_at else "",
                "sources": [
                    {
                        "page_title": s.page_title,
                        "source_url": s.source_url,
                        "heading": s.heading,
                        "snippet": s.snippet,
                        "similarity_score": s.similarity_score,
                    }
                    for s in m.sources.all()
                ],
            })
        return Response({
            "status": True,
            "conversation": {
                "conversation_id": conv.conversation_id,
                "title": conv.title,
                "messages": msgs,
            },
        })

    def delete(self, request, conversation_id: str):
        conv = self._get_conv(request, conversation_id)
        if not conv:
            return Response({"status": False, "error": "Conversation not found."}, status=status.HTTP_404_NOT_FOUND)
        conv.delete()
        return Response({"status": True, "deleted": True})


class SkilTrixAIFeedbackView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        message_id = (data.get("message_id") or "").strip()
        rating = (data.get("rating") or "").strip().lower()
        comment = (data.get("comment") or "").strip()

        if rating not in ("up", "down"):
            return Response({"status": False, "error": "Rating must be 'up' or 'down'."}, status=status.HTTP_400_BAD_REQUEST)
        msg = AIMessage.objects.filter(message_id=message_id).first()
        if not msg:
            return Response({"status": False, "error": "Message not found."}, status=status.HTTP_404_NOT_FOUND)

        user = request.user if getattr(request.user, "is_authenticated", False) else None
        fb = AIUserFeedback.objects.create(message=msg, user=user, rating=rating, comment=comment[:1000])
        return Response({"status": True, "feedback_id": fb.id, "rating": fb.rating})


class SkilTrixAISourcesView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        q = (request.GET.get("q") or "").strip()
        category = (request.GET.get("category") or "").strip()
        qs = CrawledPage.objects.select_related("extracted_content").filter(is_active=True)
        if category:
            qs = qs.filter(extracted_content__category__iexact=category)
        if q:
            qs = qs.filter(extracted_content__title__icontains=q) | qs.filter(url__icontains=q)

        items = []
        for p in qs.distinct()[:50]:
            ext = getattr(p, "extracted_content", None)
            items.append({
                "page_id": p.page_id,
                "url": p.canonical_url or p.url,
                "title": ext.title if ext else p.url,
                "category": ext.category if ext else "",
                "word_count": ext.word_count if ext else 0,
                "source_type": p.source_type,
                "last_crawled_at": timezone.localtime(p.last_crawled_at).strftime("%Y-%m-%d %H:%M:%S") if p.last_crawled_at else "",
            })
        return Response({"status": True, "sources": items})


class SkilTrixAIAdminCrawlStatusView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def get(self, request):
        cfg = get_embedding_config()
        last_crawl = CrawlJob.objects.order_by("-started_at").first()
        usage_agg = AIUsageLog.objects.aggregate(
            total_input=Sum("input_tokens"),
            total_output=Sum("output_tokens"),
            total_cost=Sum("estimated_cost_usd"),
        )
        unanswered_qs = AIUsageLog.objects.filter(unanswered=True).order_by("-created_at")[:20]
        recent_questions_qs = AIUsageLog.objects.order_by("-created_at")[:20]

        return Response({
            "status": True,
            "stats": {
                "total_discovered_pages": CrawledPage.objects.count(),
                "indexed_pages": CrawledPage.objects.filter(is_active=True, crawl_status__in=("crawled", "unchanged")).count(),
                "failed_pages": CrawledPage.objects.filter(crawl_status="failed").count(),
                "pending_pages": CrawledPage.objects.filter(crawl_status="pending").count(),
                "total_chunks": KnowledgeChunk.objects.filter(is_active=True).count(),
                "total_embeddings": EmbeddingRecord.objects.filter(status="ready").count(),
                "failed_embeddings": EmbeddingRecord.objects.filter(status="failed").count(),
                "total_faqs": FAQKnowledge.objects.filter(is_active=True).count(),
                "total_code_examples": CodeExample.objects.count(),
                "last_crawl_at": timezone.localtime(last_crawl.started_at).strftime("%Y-%m-%d %H:%M:%S") if last_crawl else None,
                "embedding_model": f"{cfg['provider']}:{cfg['model_name']}",
                "total_questions": AIUsageLog.objects.count(),
                "unanswered_count": AIUsageLog.objects.filter(unanswered=True).count(),
                "total_tokens": int((usage_agg["total_input"] or 0) + (usage_agg["total_output"] or 0)),
                "estimated_cost_usd": str(usage_agg["total_cost"] or "0.000000"),
            },
            "recent_jobs": [
                {
                    "job_id": j.job_id,
                    "job_type": j.job_type,
                    "status": j.status,
                    "discovered_count": j.discovered_count,
                    "crawled_count": j.crawled_count,
                    "unchanged_count": j.unchanged_count,
                    "failed_count": j.failed_count,
                    "log_summary": j.log_summary,
                    "started_at": timezone.localtime(j.started_at).strftime("%Y-%m-%d %H:%M:%S") if j.started_at else "",
                }
                for j in CrawlJob.objects.order_by("-started_at")[:10]
            ],
            "unanswered_questions": [
                {
                    "question": u.question_preview,
                    "created_at": timezone.localtime(u.created_at).strftime("%Y-%m-%d %H:%M:%S") if u.created_at else "",
                }
                for u in unanswered_qs
            ],
            "recent_questions": [
                {
                    "question": u.question_preview,
                    "grounded": u.grounded,
                    "latency_ms": u.latency_ms,
                    "created_at": timezone.localtime(u.created_at).strftime("%Y-%m-%d %H:%M:%S") if u.created_at else "",
                }
                for u in recent_questions_qs
            ],
        })


class SkilTrixAIAdminStartCrawlView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        mode = (data.get("mode") or "incremental").strip().lower()
        base_url = (data.get("base_url") or "https://skiltrix.ascentracoresolutions.com").strip()
        sync_local = bool(data.get("sync_local", True))
        seed_urls = data.get("urls") if isinstance(data.get("urls"), list) else None

        local_sync_res = sync_local_skiltrix_sources(base_domain=base_url) if sync_local else {"synced": 0, "unchanged": 0, "chunks_created": 0}
        crawl_res = None
        if mode in ("full", "incremental", "single") and data.get("crawl_web", False):
            crawler = SkilTrixWebsiteCrawler(base_url=base_url)
            job = crawler.crawl(seed_urls=seed_urls, job_type=mode, triggered_by=request.user)
            extract_res = process_pending_crawled_pages()
            crawl_res = {
                "job_id": job.job_id,
                "status": job.status,
                "log_summary": job.log_summary,
                "extracted": extract_res,
            }

        return Response({
            "status": True,
            "local_sync": local_sync_res,
            "web_crawl": crawl_res,
        })


class SkilTrixAIAdminReindexView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        force = bool(data.get("force_reindex", False))
        chunk_ids = data.get("chunk_ids") if isinstance(data.get("chunk_ids"), list) else None
        job = index_knowledge_chunks(chunk_ids=chunk_ids, force_reindex=force)
        return Response({
            "status": True,
            "job_id": job.job_id,
            "indexing_status": job.status,
            "embedding_model": job.embedding_model,
            "dimension": job.dimension,
            "total_chunks": job.total_chunks,
            "embedded_count": job.embedded_count,
            "skipped_count": job.skipped_count,
            "failed_count": job.failed_count,
        })


class SkilTrixAIAdminIndexedPagesView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def get(self, request):
        q = (request.GET.get("q") or "").strip()
        status_filter = (request.GET.get("status") or "").strip()
        qs = CrawledPage.objects.select_related("extracted_content").annotate(chunk_count=Count("chunks")).order_by("-updated_at")
        if status_filter:
            qs = qs.filter(crawl_status=status_filter)
        if q:
            qs = qs.filter(url__icontains=q) | qs.filter(extracted_content__title__icontains=q)

        pages = [
            {
                "page_id": p.page_id,
                "url": p.url,
                "title": p.extracted_content.title if hasattr(p, "extracted_content") and p.extracted_content else p.url,
                "category": p.extracted_content.category if hasattr(p, "extracted_content") and p.extracted_content else "",
                "source_type": p.source_type,
                "crawl_status": p.crawl_status,
                "http_status": p.http_status,
                "chunk_count": p.chunk_count,
                "word_count": p.extracted_content.word_count if hasattr(p, "extracted_content") and p.extracted_content else 0,
                "last_crawled_at": timezone.localtime(p.last_crawled_at).strftime("%Y-%m-%d %H:%M:%S") if p.last_crawled_at else "",
            }
            for p in qs.distinct()[:100]
        ]
        return Response({"status": True, "pages": pages})


class SkilTrixAIAdminPageDetailView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def get(self, request, page_id: str):
        page = CrawledPage.objects.select_related("extracted_content").filter(page_id=page_id).first()
        if not page:
            return Response({"status": False, "error": "Page not found."}, status=status.HTTP_404_NOT_FOUND)
        ext = getattr(page, "extracted_content", None)
        chunks = [
            {
                "chunk_id": c.chunk_id,
                "chunk_index": c.chunk_index,
                "heading": c.heading,
                "content_type": c.content_type,
                "programming_language": c.programming_language,
                "content": c.content,
            }
            for c in page.chunks.filter(is_active=True).order_by("chunk_index")
        ]
        return Response({
            "status": True,
            "page": {
                "page_id": page.page_id,
                "url": page.url,
                "title": ext.title if ext else page.url,
                "main_text": ext.main_text if ext else "",
                "chunks": chunks,
            },
        })

    def delete(self, request, page_id: str):
        deleted, _ = CrawledPage.objects.filter(page_id=page_id).delete()
        if not deleted:
            return Response({"status": False, "error": "Page not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"status": True, "deleted": True})


class SkilTrixAIAdminDebugLogsView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def get(self, request):
        from .models import AIRequestDebugLog

        limit = min(100, max(1, int(request.query_params.get("limit", 30))))
        intent_filter = (request.query_params.get("intent") or "").strip()
        qs = AIRequestDebugLog.objects.all()
        if intent_filter:
            qs = qs.filter(detected_intent=intent_filter)

        logs = [
            {
                "id": item.id,
                "conversation_id": item.conversation.conversation_id if item.conversation else None,
                "original_message": item.original_message[:500],
                "detected_intent": item.detected_intent,
                "extracted_code": item.extracted_code,
                "detected_language": item.detected_language,
                "selected_compiler": item.selected_compiler,
                "compiler_input": item.compiler_input,
                "compiler_output": item.compiler_output,
                "retrieved_chunks": item.retrieved_chunks_json,
                "final_answer": item.final_answer[:1000],
                "source_references": item.source_references_json,
                "latency_ms": item.latency_ms,
                "created_at": timezone.localtime(item.created_at).strftime("%Y-%m-%d %H:%M:%S") if item.created_at else "",
            }
            for item in qs[:limit]
        ]
        return Response({"status": True, "logs": logs})


def _sync_verified_qa_to_faq(qa: VerifiedQA) -> None:
    """Keep FAQKnowledge synchronized with published & verified Admin Q&As."""
    faq_hash = hash_text(f"{qa.question.strip().lower()}||{qa.answer.strip()}")
    if qa.is_published and qa.is_verified:
        if qa.linked_faq_id:
            faq = qa.linked_faq
            faq.question = qa.question
            faq.answer = qa.answer
            faq.category = qa.category or "General"
            faq.source_url = f"/ai-knowledge/qa/{qa.qa_id}"
            faq.content_hash = faq_hash
            faq.is_active = True
            faq.save()
        else:
            faq = FAQKnowledge.objects.create(
                question=qa.question,
                answer=qa.answer,
                category=qa.category or "General",
                source_url=f"/ai-knowledge/qa/{qa.qa_id}",
                content_hash=faq_hash,
                is_active=True,
            )
            qa.linked_faq = faq
            qa.save(update_fields=["linked_faq"])
    elif qa.linked_faq_id:
        qa.linked_faq.is_active = False
        qa.linked_faq.save(update_fields=["is_active"])


def _record_knowledge_history(
    *,
    article: AdminKnowledgeArticle | None = None,
    entity_type: str = "article",
    entity_id: str = "",
    version: int = 1,
    action: str = "updated",
    title_snapshot: str = "",
    content_snapshot: str = "",
    audit_note: str = "",
    user=None,
) -> None:
    KnowledgeVersionHistory.objects.create(
        article=article,
        entity_type=entity_type,
        entity_id=entity_id,
        version=version,
        action=action,
        title_snapshot=title_snapshot[:300],
        content_snapshot=content_snapshot[:10000],
        audit_note=audit_note[:500],
        changed_by=user if getattr(user, "is_authenticated", False) else None,
    )


class SkilTrixAIAdminArticlesView(APIView):
    permission_classes = [IsSkilTrixAdmin]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get(self, request):
        q = (request.GET.get("q") or "").strip()
        category = (request.GET.get("category") or "").strip()
        language = (request.GET.get("language") or "").strip()
        proc_status = (request.GET.get("status") or "").strip()
        published = (request.GET.get("published") or "").strip().lower()

        qs = AdminKnowledgeArticle.objects.select_related("created_by", "updated_by", "linked_page").all()
        if q:
            qs = qs.filter(Q(title__icontains=q) | Q(topic__icontains=q) | Q(content__icontains=q))
        if category:
            qs = qs.filter(category__iexact=category)
        if language:
            qs = qs.filter(programming_language__iexact=language)
        if proc_status:
            qs = qs.filter(processing_status=proc_status)
        if published in ("true", "1"):
            qs = qs.filter(is_published=True)
        elif published in ("false", "0"):
            qs = qs.filter(is_published=False)

        serializer = AdminKnowledgeArticleSerializer(qs[:100], many=True)
        return Response({"status": True, "articles": serializer.data})

    def post(self, request):
        file_obj = request.FILES.get("file")
        data = request.data.copy() if hasattr(request.data, "copy") else dict(request.data or {})

        if file_obj:
            ok, err = validate_uploaded_knowledge_file(file_obj)
            if not ok:
                return Response({"status": False, "error": err}, status=status.HTTP_400_BAD_REQUEST)
            if not data.get("title"):
                data["title"] = file_obj.name.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()
            data.setdefault("source_type", "file_upload")
            data.setdefault("source_label", file_obj.name)

        serializer = AdminKnowledgeArticleSerializer(data=data)
        if not serializer.is_valid():
            return Response({"status": False, "errors": serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

        article = serializer.save(
            created_by=request.user,
            updated_by=request.user,
            uploaded_file=file_obj if file_obj else None,
            original_filename=file_obj.name if file_obj else "",
            file_size_bytes=getattr(file_obj, "size", 0) if file_obj else 0,
            processing_status="pending",
        )
        _record_knowledge_history(
            article=article,
            entity_type="article",
            entity_id=article.article_id,
            version=article.version,
            action="created",
            title_snapshot=article.title,
            content_snapshot=article.content,
            audit_note=f"Created ({article.source_type})",
            user=request.user,
        )
        return Response({"status": True, "article": AdminKnowledgeArticleSerializer(article).data}, status=status.HTTP_201_CREATED)


class SkilTrixAIAdminArticleDetailView(APIView):
    permission_classes = [IsSkilTrixAdmin]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get(self, request, article_id: str):
        article = AdminKnowledgeArticle.objects.filter(article_id=article_id).first()
        if not article:
            return Response({"status": False, "error": "Article not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"status": True, "article": AdminKnowledgeArticleSerializer(article).data})

    def patch(self, request, article_id: str):
        article = AdminKnowledgeArticle.objects.filter(article_id=article_id).first()
        if not article:
            return Response({"status": False, "error": "Article not found."}, status=status.HTTP_404_NOT_FOUND)

        was_published = article.is_published
        serializer = AdminKnowledgeArticleSerializer(article, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response({"status": False, "errors": serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

        updated = serializer.save(updated_by=request.user, version=article.version + 1)
        if updated.linked_page_id and "is_published" in request.data:
            updated.linked_page.is_active = updated.is_published
            updated.linked_page.save(update_fields=["is_active"])
            updated.linked_page.chunks.update(is_active=updated.is_published)

        action = "updated"
        if not was_published and updated.is_published:
            action = "published"
        elif was_published and not updated.is_published:
            action = "unpublished"

        _record_knowledge_history(
            article=updated,
            entity_type="article",
            entity_id=updated.article_id,
            version=updated.version,
            action=action,
            title_snapshot=updated.title,
            content_snapshot=updated.content,
            audit_note=f"Article {action}",
            user=request.user,
        )
        return Response({"status": True, "article": AdminKnowledgeArticleSerializer(updated).data})

    def delete(self, request, article_id: str):
        article = AdminKnowledgeArticle.objects.filter(article_id=article_id).first()
        if not article:
            return Response({"status": False, "error": "Article not found."}, status=status.HTTP_404_NOT_FOUND)
        _record_knowledge_history(
            article=None,
            entity_type="article",
            entity_id=article.article_id,
            version=article.version,
            action="deleted",
            title_snapshot=article.title,
            audit_note="Deleted from Admin Training Center",
            user=request.user,
        )
        if article.linked_page_id:
            article.linked_page.delete()
        article.delete()
        return Response({"status": True, "deleted": True})


class SkilTrixAIAdminQAListCreateView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def get(self, request):
        q = (request.GET.get("q") or "").strip()
        category = (request.GET.get("category") or "").strip()
        language = (request.GET.get("language") or "").strip()
        verified = (request.GET.get("verified") or "").strip().lower()

        qs = VerifiedQA.objects.select_related("linked_article").all()
        if q:
            qs = qs.filter(Q(question__icontains=q) | Q(answer__icontains=q) | Q(topic__icontains=q))
        if category:
            qs = qs.filter(category__iexact=category)
        if language:
            qs = qs.filter(programming_language__iexact=language)
        if verified in ("true", "1"):
            qs = qs.filter(is_verified=True)
        elif verified in ("false", "0"):
            qs = qs.filter(is_verified=False)

        return Response({"status": True, "qas": VerifiedQASerializer(qs[:120], many=True).data})

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        serializer = VerifiedQASerializer(data=data)
        if not serializer.is_valid():
            return Response({"status": False, "errors": serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

        linked_article = None
        if data.get("linked_article_id"):
            linked_article = AdminKnowledgeArticle.objects.filter(article_id=data["linked_article_id"]).first()

        qa = serializer.save(created_by=request.user, updated_by=request.user, linked_article=linked_article)
        _sync_verified_qa_to_faq(qa)
        _record_knowledge_history(
            entity_type="verified_qa",
            entity_id=qa.qa_id,
            version=1,
            action="created",
            title_snapshot=qa.question[:300],
            content_snapshot=qa.answer,
            audit_note="Verified Q&A created",
            user=request.user,
        )
        return Response({"status": True, "qa": VerifiedQASerializer(qa).data}, status=status.HTTP_201_CREATED)


class SkilTrixAIAdminQADetailView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def patch(self, request, qa_id: str):
        qa = VerifiedQA.objects.filter(qa_id=qa_id).first()
        if not qa:
            return Response({"status": False, "error": "Q&A not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = VerifiedQASerializer(qa, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response({"status": False, "errors": serializer.errors}, status=status.HTTP_400_BAD_REQUEST)
        updated = serializer.save(updated_by=request.user)
        _sync_verified_qa_to_faq(updated)
        _record_knowledge_history(
            entity_type="verified_qa",
            entity_id=updated.qa_id,
            version=1,
            action="updated",
            title_snapshot=updated.question[:300],
            content_snapshot=updated.answer,
            audit_note="Verified Q&A updated",
            user=request.user,
        )
        return Response({"status": True, "qa": VerifiedQASerializer(updated).data})

    def delete(self, request, qa_id: str):
        qa = VerifiedQA.objects.filter(qa_id=qa_id).first()
        if not qa:
            return Response({"status": False, "error": "Q&A not found."}, status=status.HTTP_404_NOT_FOUND)
        if qa.linked_faq_id:
            qa.linked_faq.delete()
        qa.delete()
        return Response({"status": True, "deleted": True})


class SkilTrixAIAdminTrainingJobsView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def get(self, request):
        status_filter = (request.GET.get("status") or "").strip()
        qs = TrainingJob.objects.select_related("target_article").all()
        if status_filter:
            qs = qs.filter(status=status_filter)
        return Response({"status": True, "jobs": TrainingJobSerializer(qs[:60], many=True).data})


class SkilTrixAIAdminVersionHistoryView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def get(self, request):
        qs = KnowledgeVersionHistory.objects.select_related("changed_by").all()
        return Response({"status": True, "history": KnowledgeVersionHistorySerializer(qs[:80], many=True).data})


class SkilTrixAIAdminArticleTrainView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def post(self, request, article_id: str):
        article = AdminKnowledgeArticle.objects.filter(article_id=article_id).first()
        if not article:
            return Response({"status": False, "error": "Article not found."}, status=status.HTTP_404_NOT_FOUND)
        job = ingest_admin_article(article, user=request.user)
        article.refresh_from_db()
        return Response({
            "status": job.status == "completed",
            "job": TrainingJobSerializer(job).data,
            "article": AdminKnowledgeArticleSerializer(article).data,
            "error": job.error_message,
        }, status=status.HTTP_200_OK if job.status == "completed" else status.HTTP_400_BAD_REQUEST)


class SkilTrixAIAdminTrainPendingView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def post(self, request):
        pending = AdminKnowledgeArticle.objects.filter(processing_status__in=("pending", "failed"))[:50]
        completed = 0
        failed = 0
        jobs = []
        for art in pending:
            job = ingest_admin_article(art, user=request.user)
            jobs.append(TrainingJobSerializer(job).data)
            if job.status == "completed":
                completed += 1
            else:
                failed += 1
        return Response({
            "status": True,
            "processed": completed + failed,
            "completed": completed,
            "failed": failed,
            "jobs": jobs,
        })


class SkilTrixAIAdminUnansweredListView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def get(self, request):
        status_filter = (request.GET.get("status") or "pending").strip()
        q = (request.GET.get("q") or "").strip()
        qs = UnansweredQuestion.objects.select_related("linked_article", "saved_as_qa").all()
        if status_filter and status_filter != "all":
            qs = qs.filter(status=status_filter)
        if q:
            qs = qs.filter(question__icontains=q)
        return Response({
            "status": True,
            "counts": {
                "pending": UnansweredQuestion.objects.filter(status="pending").count(),
                "resolved": UnansweredQuestion.objects.filter(status="resolved").count(),
                "ignored": UnansweredQuestion.objects.filter(status="ignored").count(),
            },
            "questions": UnansweredQuestionSerializer(qs[:100], many=True).data,
        })


class SkilTrixAIAdminUnansweredResolveView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def post(self, request, record_id: str):
        rec = UnansweredQuestion.objects.filter(record_id=record_id).first()
        if not rec:
            return Response({"status": False, "error": "Unanswered question not found."}, status=status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        action = (data.get("action") or "resolve").strip().lower()
        if action == "ignore":
            rec.status = "ignored"
            rec.resolved_by = request.user
            rec.resolved_at = timezone.now()
            rec.save(update_fields=["status", "resolved_by", "resolved_at"])
            return Response({"status": True, "record": UnansweredQuestionSerializer(rec).data})

        answer_text = (data.get("answer") or "").strip()
        if not answer_text:
            return Response({"status": False, "error": "Answer text is required to resolve."}, status=status.HTTP_400_BAD_REQUEST)

        linked_article = None
        if data.get("linked_article_id"):
            linked_article = AdminKnowledgeArticle.objects.filter(article_id=data["linked_article_id"]).first()

        qa_obj = None
        if data.get("save_as_qa", True):
            alts = data.get("alternative_questions") or []
            if isinstance(alts, str):
                alts = [s.strip() for s in alts.splitlines() if s.strip()]
            kws = data.get("keywords") or []
            if isinstance(kws, str):
                kws = [s.strip() for s in kws.split(",") if s.strip()]
            qa_obj = VerifiedQA.objects.create(
                question=rec.question,
                answer=answer_text,
                alternative_questions=alts,
                keywords=kws,
                category=(data.get("category") or rec.category or "General")[:120],
                topic=(data.get("topic") or "")[:200],
                programming_language=(data.get("programming_language") or rec.programming_language or "")[:40],
                is_verified=True,
                is_published=True,
                linked_article=linked_article,
                created_by=request.user,
                updated_by=request.user,
            )
            _sync_verified_qa_to_faq(qa_obj)
            _record_knowledge_history(
                entity_type="verified_qa",
                entity_id=qa_obj.qa_id,
                version=1,
                action="created",
                title_snapshot=qa_obj.question[:300],
                content_snapshot=qa_obj.answer,
                audit_note=f"Resolved from unanswered question {rec.record_id}",
                user=request.user,
            )

        rec.status = "resolved"
        rec.resolved_answer = answer_text
        rec.linked_article = linked_article
        rec.saved_as_qa = qa_obj
        rec.resolved_by = request.user
        rec.resolved_at = timezone.now()
        rec.save()

        return Response({
            "status": True,
            "record": UnansweredQuestionSerializer(rec).data,
            "qa": VerifiedQASerializer(qa_obj).data if qa_obj else None,
        })


class SkilTrixAIAdminUnansweredRetestView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def post(self, request, record_id: str):
        rec = UnansweredQuestion.objects.filter(record_id=record_id).first()
        if not rec:
            return Response({"status": False, "error": "Unanswered question not found."}, status=status.HTTP_404_NOT_FOUND)
        result = answer_with_skiltrix_rag(
            question=rec.question,
            user=request.user,
            category=rec.category or "",
            programming_language=rec.programming_language or "",
        )
        return Response({"status": True, "test_result": result})


class SkilTrixAIAdminPlaygroundTestView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def post(self, request):
        from .intent import classify_intent, detect_retrieval_mode
        from .retrieval import retrieve_knowledge

        data = request.data if isinstance(request.data, dict) else {}
        question = (data.get("question") or "").strip()
        if not question:
            return Response({"status": False, "error": "Question is required."}, status=status.HTTP_400_BAD_REQUEST)
        category = (data.get("category") or "").strip()
        language = (data.get("programming_language") or "").strip()

        intent_res = classify_intent(question)
        mode = detect_retrieval_mode(intent_res.cleaned_query)
        retrieved = retrieve_knowledge(
            query=intent_res.cleaned_query,
            top_k=5,
            category=category,
            programming_language=language,
            min_score=0.20,
            retrieval_mode=mode,
        ) if intent_res.requires_retrieval else []

        rag_res = answer_with_skiltrix_rag(
            question=question,
            user=request.user,
            category=category,
            programming_language=language,
        )
        matched_vqa = next(
            ({"qa_id": r.verified_qa_id, "question": r.chunk.page_title, "score": r.hybrid_score} for r in retrieved if r.is_verified_qa),
            None,
        )
        inspected_docs = [
            {
                "chunk_id": r.chunk.chunk_id,
                "page_title": r.chunk.page_title,
                "source_url": r.chunk.source_url,
                "heading": r.chunk.heading,
                "category": r.chunk.category,
                "is_verified_qa": r.is_verified_qa,
                "semantic_score": r.semantic_score,
                "keyword_score": r.keyword_score,
                "hybrid_score": r.hybrid_score,
                "snippet": r.sanitized_content[:300],
            }
            for r in retrieved
        ]
        failure_reason = ""
        if not rag_res.get("is_grounded") and intent_res.requires_retrieval:
            failure_reason = "No retrieved documents exceeded the confidence threshold."

        return Response({
            "status": True,
            "playground": {
                "question": question,
                "answer": rag_res.get("answer", ""),
                "detected_intent": rag_res.get("intent") or intent_res.intent,
                "retrieval_mode": mode,
                "is_grounded": rag_res.get("is_grounded", False),
                "confidence_score": rag_res.get("confidence_score", 0.0),
                "matched_verified_qa": matched_vqa,
                "retrieved_documents": inspected_docs,
                "sources": rag_res.get("sources", []),
                "failure_reason": failure_reason,
                "latency_ms": rag_res.get("latency_ms", 0),
            },
        })


class SkilTrixAIAdminAnalyticsView(APIView):
    permission_classes = [IsSkilTrixAdmin]

    def get(self, request):
        from datetime import timedelta

        days = int(request.GET.get("days", 30) or 30)
        since = timezone.now() - timedelta(days=max(1, min(365, days)))
        category = (request.GET.get("category") or "").strip()
        language = (request.GET.get("language") or "").strip()

        usage_qs = AIUsageLog.objects.filter(created_at__gte=since)
        unans_qs = UnansweredQuestion.objects.filter(created_at__gte=since)
        if category:
            unans_qs = unans_qs.filter(category__iexact=category)
        if language:
            unans_qs = unans_qs.filter(programming_language__iexact=language)

        total_questions = usage_qs.count()
        unanswered_in_range = usage_qs.filter(unanswered=True).count()
        failure_rate = round((unanswered_in_range / total_questions) * 100, 1) if total_questions else 0.0

        fb_up = AIUserFeedback.objects.filter(created_at__gte=since, rating="up").count()
        fb_down = AIUserFeedback.objects.filter(created_at__gte=since, rating="down").count()
        fb_total = fb_up + fb_down
        helpful_pct = round((fb_up / fb_total) * 100, 1) if fb_total else 0.0

        last_idx = IndexingJob.objects.filter(status="completed").order_by("-finished_at").first()
        top_questions = list(
            usage_qs.exclude(question_preview="")
            .values("question_preview")
            .annotate(count=Count("id"))
            .order_by("-count")[:8]
        )
        insufficient_topics = list(
            unans_qs.values("category", "programming_language")
            .annotate(count=Count("id"))
            .order_by("-count")[:8]
        )

        return Response({
            "status": True,
            "analytics": {
                "total_knowledge_articles": AdminKnowledgeArticle.objects.count(),
                "total_training_records": KnowledgeChunk.objects.filter(is_active=True).count() + VerifiedQA.objects.filter(is_published=True).count(),
                "total_verified_qas": VerifiedQA.objects.filter(is_verified=True, is_published=True).count(),
                "total_unanswered_questions": UnansweredQuestion.objects.filter(status="pending").count(),
                "total_user_questions": total_questions,
                "helpful_count": fb_up,
                "incorrect_reports": fb_down,
                "helpful_percentage": helpful_pct,
                "retrieval_failure_rate": failure_rate,
                "indexing_status": last_idx.status if last_idx else "not_run",
                "last_successful_indexing_at": timezone.localtime(last_idx.finished_at).strftime("%Y-%m-%d %H:%M:%S") if (last_idx and last_idx.finished_at) else None,
                "top_topics": [{"topic": t["question_preview"], "count": t["count"]} for t in top_questions],
                "insufficient_topics": [
                    {"topic": t["category"] or t["programming_language"] or "General", "count": t["count"]}
                    for t in insufficient_topics
                ],
            },
        })
