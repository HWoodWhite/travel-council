import base64
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from functools import wraps

from ..repositories import mock_repository
from ..repositories.business_store import BusinessStore
from ..schemas import CityStop, JoinTripPayload, Member, Trip, TripCreate, User


class TripNotFoundError(LookupError):
    pass


class TripFullError(ValueError):
    pass

class MemberRemovalError(ValueError):
    pass


def serialized(method):
    """Coordinate legacy trip mutations with C's local SQLite transaction port."""
    @wraps(method)
    def call(*args, **kwargs):
        with mock_repository.lock:
            return method(*args, **kwargs)
    return call


class TripService:
    def _avatar_for_client(self, avatar_url: str) -> str:
        if os.getenv("AUTH_DEV_MODE", "1") != "1" or not avatar_url.startswith("/static/avatars/"):
            return avatar_url
        path = Path(__file__).resolve().parents[2] / "data" / "avatars" / Path(avatar_url).name
        if not path.exists():
            return avatar_url
        mime = "image/png" if path.suffix.lower() == ".png" else "image/webp" if path.suffix.lower() == ".webp" else "image/jpeg"
        return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"

    def _hydrate_members(self, trip: Trip) -> Trip:
        members = []
        for member in trip.members:
            user = mock_repository.get_user(member.id)
            nickname = member.nickname
            avatar = member.avatar
            if user is not None:
                if user.nickname != "微信用户":
                    nickname = user.nickname
                if user.avatar_url:
                    avatar = self._avatar_for_client(user.avatar_url)
            members.append(
                member.model_copy(
                    update={
                        "nickname": nickname,
                        "avatar": avatar,
                        "submitted": mock_repository.has_submitted_preference(trip.id, member.id),
                    }
                )
            )
        return trip.model_copy(update={"members": members})

    @serialized
    def get_trip(self, trip_id: str) -> Trip:
        trip = mock_repository.get_trip(trip_id)
        if trip is None:
            raise TripNotFoundError(trip_id)
        return self._hydrate_members(trip)

    @serialized
    def get_trip_for_user(self, trip_id: str, user: User) -> Trip:
        trip = self.get_trip(trip_id)
        if trip.id != "demo-trip" and not mock_repository.has_membership(trip.id, user.id):
            raise PermissionError(trip_id)
        return trip

    @serialized
    def list_trips(self, user: User):
        return [self._hydrate_members(trip) for trip in mock_repository.list_trips_for_user(user.id)]

    @serialized
    def archive_trip_for_user(self, trip_id: str, user: User):
        trip = self.get_trip_for_user(trip_id, user)
        end_at = datetime.strptime(f"{trip.end_date or trip.start_date} {trip.end_time or '23:59'}", "%Y-%m-%d %H:%M")
        if trip.status != "dissolved" and end_at > datetime.now():
            raise ValueError("只有已结束或已解散的旅行可以删除")
        mock_repository.archive_membership(trip_id, user.id)

    def list_recycle_bin(self, user: User):
        result = []
        for trip, archived_at in mock_repository.list_archived_trips_for_user(user.id):
            expires_at = archived_at + timedelta(days=14)
            result.append({
                "trip": self._hydrate_members(trip),
                "archived_at": archived_at,
                "expires_at": expires_at,
            })
        return result

    @serialized
    def restore_trip_for_user(self, trip_id: str, user: User):
        entries = {trip.id for trip, _ in mock_repository.list_archived_trips_for_user(user.id)}
        if trip_id not in entries:
            raise TripNotFoundError(trip_id)
        mock_repository.restore_membership(trip_id, user.id)
        return self.get_trip_for_user(trip_id, user)

    @serialized
    def dissolve_trip(self, trip_id: str, user: User) -> Trip:
        trip = self.get_trip_for_user(trip_id, user)
        if trip.organizer_id != user.id:
            raise PermissionError(trip_id)
        if trip.status == "dissolved":
            return trip
        end_at = datetime.strptime(f"{trip.end_date or trip.start_date} {trip.end_time or '23:59'}", "%Y-%m-%d %H:%M")
        if end_at < datetime.now():
            raise ValueError("已结束的旅行无需解散，可以直接删除记录")
        return self._hydrate_members(mock_repository.save_trip(trip.model_copy(update={"status": "dissolved"})))

    @serialized
    def create_trip(self, payload: TripCreate, user: User) -> Trip:
        cities = list(dict.fromkeys(city.strip() for city in payload.cities if city.strip()))
        if not cities:
            raise ValueError("请至少选择一座城市")
        if len(cities) > 5:
            raise ValueError("一次旅行最多选择五座城市")

        try:
            start_at = datetime.strptime(f"{payload.start_date} {payload.start_time}", "%Y-%m-%d %H:%M")
            end_at = datetime.strptime(f"{payload.end_date} {payload.end_time}", "%Y-%m-%d %H:%M")
        except ValueError as error:
            raise ValueError("开始或结束时间格式不正确") from error
        if end_at <= start_at:
            raise ValueError("结束时间必须晚于开始时间")
        days = (end_at.date() - start_at.date()).days + 1
        if days > 5:
            raise ValueError("当前版本最多支持五天旅行")

        trip_id = f"trip-{uuid4().hex[:8]}"
        organizer_id = user.id
        invite_code = uuid4().hex[:6].upper()

        city_stops = [
            CityStop(
                city=city,
                theme="城市顺序与停留天数等待后续规划",
            )
            for city in cities
        ]

        trip = Trip(
            id=trip_id,
            title=payload.title.strip(),
            start_date=payload.start_date,
            start_time=payload.start_time,
            end_date=payload.end_date,
            end_time=payload.end_time,
            days=days,
            status="collecting",
            current_version=1,
            organizer_id=organizer_id,
            invite_code=invite_code,
            cities=city_stops,
            members=[
                Member(
                    id=organizer_id,
                    nickname=payload.organizer_nickname.strip(),
                    submitted=False,
                    avatar=user.avatar_url or user.nickname[:1],
                    role="organizer",
                )
            ],
        )
        saved_trip = mock_repository.save_trip(trip)
        mock_repository.add_membership(saved_trip.id, user.id, "organizer")
        return self._hydrate_members(saved_trip)

    def remove_member(self, trip_id: str, member_id: str, user: User) -> Trip:
        repo = mock_repository
        with BusinessStore(repo).transaction(trip_id) as (trip, state):
            if trip.organizer_id != user.id or not repo.has_membership(trip_id, user.id):
                raise PermissionError(trip_id)
            if member_id == trip.organizer_id:
                raise MemberRemovalError("发起人不能踢出自己")
            if not self._roster_open(trip, state):
                raise MemberRemovalError("开始规划后不能直接踢出成员")
            removed = next((member for member in trip.members if member.id == member_id), None)
            if removed is None:
                raise MemberRemovalError("成员不存在或已经离开")
            trip.members = [member for member in trip.members if member.id != member_id]
            repo.remove_membership(trip_id, member_id, connection=repo.connection)
            repo.save_join_request(trip_id, member_id, removed.nickname, "removed", connection=repo.connection)
            return self._hydrate_members(trip)

    @staticmethod
    def _roster_open(trip, state):
        return trip.status in {"collecting", "ready_to_plan"} and not state.plans and not state.active_run_id

    @serialized
    def list_join_requests(self, trip_id: str, user: User, include_resolved: bool = False):
        trip = self.get_trip_for_user(trip_id, user)
        if trip.organizer_id != user.id:
            raise PermissionError(trip_id)
        closed = self._join_requests_closed(trip)
        result = []
        for row in mock_repository.list_join_requests(trip_id):
            status = "expired" if closed and row["status"] == "pending" else row["status"]
            if include_resolved or (status == "pending" and trip.status in {"collecting", "ready_to_plan"}):
                result.append({"user_id": row["user_id"], "nickname": row["nickname"],
                               "requested_at": row["requested_at"], "status": status})
        return result

    @staticmethod
    def _join_requests_closed(trip):
        if trip.status in {"reviewing", "revising", "manual_resolution", "confirmed", "dissolved"}:
            return True
        return trip.status == "awaiting_decision" and BusinessStore(mock_repository).get_plan_version(trip.id, 1) is not None

    def review_join_request(self, trip_id: str, member_id: str, approve: bool, user: User) -> Trip:
        repo = mock_repository
        with BusinessStore(repo).transaction(trip_id) as (trip, state):
            if trip.organizer_id != user.id or not repo.has_membership(trip_id, user.id):
                raise PermissionError(trip_id)
            request = repo.get_join_request(trip_id, member_id)
            if request is not None and request["status"] == "expired":
                raise MemberRemovalError("V1 行程已发布，重新加入申请已过期")
            if not self._roster_open(trip, state):
                raise MemberRemovalError("规划期间不能审批重新加入申请")
            if request is None or request["status"] != "pending":
                raise MemberRemovalError("加入申请不存在或已处理")
            if not approve:
                repo.save_join_request(trip_id, member_id, request["nickname"], "rejected", connection=repo.connection)
                return self._hydrate_members(trip)
            if len(trip.members) >= 6:
                raise TripFullError("旅行成员已满")
            applicant = repo.get_user(member_id)
            if applicant is None or any(member.id == member_id for member in trip.members):
                raise MemberRemovalError("申请用户不存在或已经在小队中")
            trip.members.append(Member(
                id=member_id, nickname=applicant.nickname, avatar=applicant.avatar_url or applicant.nickname[:1],
            ))
            repo.add_membership(trip_id, member_id, "member", connection=repo.connection)
            repo.save_join_request(trip_id, member_id, applicant.nickname, "approved", connection=repo.connection)
            return self._hydrate_members(trip)

    @serialized
    def join_trip(self, payload: JoinTripPayload, user: User) -> Trip | None:
        repo = mock_repository
        invited = repo.get_trip_by_invite_code(payload.invite_code)
        if invited is None:
            raise TripNotFoundError(payload.invite_code)
        with BusinessStore(repo).transaction(invited.id) as (trip, state):
            if trip.status == "dissolved":
                raise TripFullError("旅行已解散，不能加入")
            if repo.has_membership(trip.id, user.id):
                return self._hydrate_members(trip)
            previous = repo.get_join_request(trip.id, user.id)
            if not self._roster_open(trip, state):
                if previous is not None and previous["status"] in {"pending", "expired"} and state.plans:
                    raise TripFullError("V1 行程已发布，重新加入申请已过期")
                if previous is not None and previous["status"] == "pending":
                    return None
                raise TripFullError("开始规划后不能加入新成员")
            if previous is not None:
                if previous["status"] != "pending":
                    repo.save_join_request(trip.id, user.id, user.nickname, "pending", connection=repo.connection)
                return None
            existing = next((member for member in trip.members if member.id == user.id), None)
            if existing is not None:
                repo.add_membership(trip.id, user.id, existing.role, connection=repo.connection)
                return self._hydrate_members(trip)
            if len(trip.members) >= 6:
                raise TripFullError("旅行成员已满")
            nickname = payload.nickname.strip()
            if not nickname:
                raise ValueError("请输入成员昵称")
            trip.members.append(Member(id=user.id, nickname=nickname, avatar=user.avatar_url or user.nickname[:1]))
            repo.add_membership(trip.id, user.id, "member", connection=repo.connection)
            return self._hydrate_members(trip)


trip_service = TripService()
